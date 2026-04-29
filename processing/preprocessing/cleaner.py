"""Data Cleaner Module

Provides data cleaning operations for financial datasets.
Handles missing values, outliers, duplicates, and general data hygiene.
"""

from typing import List, Dict, Optional, Tuple, Any
from datetime import datetime
import pandas as pd
import numpy as np
from dataclasses import dataclass


@dataclass
class CleaningAction:
    """Represents a cleaning action performed on the data."""
    action_type: str  # "missing", "outlier", "duplicate", "format"
    column: str
    rows_affected: int
    description: str
    parameters: Dict[str, Any] = None


class DataCleaner:
    """Financial Data Cleaner

    Provides methods to clean OHLCV datasets, handling missing values,
    outliers, duplicates, and formatting issues.
    """

    def __init__(self):
        self.actions: List[CleaningAction] = []

    def clean(self, df: pd.DataFrame, 
              missing_method: str = "fill",
              outlier_method: str = "iqr",
              remove_dup: bool = True) -> pd.DataFrame:
        """Perform a standard cleaning pipeline.

        Args:
            df: Input DataFrame with OHLCV data
            missing_method: How to handle missing values ('fill', 'drop', 'forward')
            outlier_method: Method for outlier detection ('iqr', 'zscore')
            remove_dup: Whether to remove duplicate rows

        Returns:
            Cleaned DataFrame
        """
        # Reset actions log
        self.actions = []
        
        # Make a copy to avoid modifying original
        cleaned = df.copy()
        
        # 1. Handle missing values
        cleaned = self.handle_missing_values(cleaned, method=missing_method)
        
        # 2. Detect and handle outliers (we'll cap them rather than remove)
        cleaned = self.handle_outliers(cleaned, method=outlier_method)
        
        # 3. Remove duplicates
        if remove_dup:
            cleaned = self.remove_duplicates(cleaned)
            
        # 4. Ensure proper data types
        cleaned = self._ensure_dtypes(cleaned)
        
        return cleaned

    def handle_missing_values(self, df: pd.DataFrame, 
                              method: str = "fill",
                              fill_value: Any = None) -> pd.DataFrame:
        """Handle missing values in the DataFrame.

        Args:
            df: Input DataFrame
            method: 'fill' (with fill_value or forward), 'drop', 'forward'
            fill_value: Value to use for filling (if method='fill' and fill_value provided)

        Returns:
            DataFrame with missing values handled
        """
        if df.isna().sum().sum() == 0:
            return df  # No missing values
        
        original_rows = len(df)
        cleaned = df.copy()
        
        if method == "drop":
            cleaned = cleaned.dropna()
            rows_removed = original_rows - len(cleaned)
            self._log_action("missing", "all", rows_removed, 
                           f"Dropped {rows_removed} rows with missing values")
        elif method == "forward":
            cleaned = cleaned.fillna(method="ffill")
            filled_count = df.isna().sum().sum() - cleaned.isna().sum().sum()
            self._log_action("missing", "all", int(filled_count),
                           f"Forward-filled {filled_count} missing values")
        elif method == "fill":
            if fill_value is None:
                # For numeric columns fill with median, for others with mode
                fill_dict = {}
                for col in cleaned.columns:
                    if pd.api.types.is_numeric_dtype(cleaned[col]):
                        fill_dict[col] = cleaned[col].median()
                    else:
                        fill_dict[col] = cleaned[col].mode()[0] if not cleaned[col].mode().empty else None
                cleaned = cleaned.fillna(fill_dict)
            else:
                cleaned = cleaned.fillna(fill_value)
            filled_count = df.isna().sum().sum() - cleaned.isna().sum().sum()
            self._log_action("missing", "all", int(filled_count),
                           f"Filled {filled_count} missing values with {fill_value if fill_value is not None else 'column-specific'}")
        else:
            raise ValueError(f"Unsupported missing value method: {method}")
            
        return cleaned

    def detect_outliers(self, df: pd.DataFrame, 
                        method: str = "iqr",
                        threshold: float = 1.5) -> Tuple[pd.DataFrame, Dict[str, List[int]]]:
        """Detect outliers in numeric columns.

        Args:
            df: Input DataFrame
            method: 'iqr' or 'zscore'
            threshold: IQR multiplier (default 1.5) or z-score threshold (default 3.0 implied)

        Returns:
            Tuple of (DataFrame with outlier flags, dict of column->list of outlier indices)
        """
        numeric_cols = df.select_dtypes(include=[np.number]).columns.tolist()
        # Exclude date column if it's numeric (unlikely)
        if "date" in numeric_cols:
            numeric_cols.remove("date")
            
        outlier_indices = {col: [] for col in numeric_cols}
        
        if method == "iqr":
            for col in numeric_cols:
                Q1 = df[col].quantile(0.25)
                Q3 = df[col].quantile(0.75)
                IQR = Q3 - Q1
                lower_bound = Q1 - threshold * IQR
                upper_bound = Q3 + threshold * IQR
                outliers = df[(df[col] < lower_bound) | (df[col] > upper_bound)]
                outlier_indices[col] = outliers.index.tolist()
        elif method == "zscore":
            from scipy import stats
            for col in numeric_cols:
                z_scores = np.abs(stats.zscore(df[col].dropna()))
                # Map back to original indices
                valid_idx = df[col].dropna().index
                outlier_mask = z_scores > threshold
                outlier_indices[col] = valid_idx[outlier_mask].tolist()
        else:
            raise ValueError(f"Unsupported outlier detection method: {method}")
            
        return df, outlier_indices

    def handle_outliers(self, df: pd.DataFrame, 
                        method: str = "iqr",
                        threshold: float = 1.5,
                        action: str = "cap") -> pd.DataFrame:
        """Handle outliers by capping, removing, or flagging.

        Args:
            df: Input DataFrame
            method: 'iqr' or 'zscore'
            threshold: IQR multiplier or z-score threshold
            action: 'cap' (winsorize), 'remove', or 'flag'

        Returns:
            DataFrame with outliers handled
        """
        if action == "flag":
            # Just detect and return flags (handled by detect_outliers)
            _, outlier_indices = self.detect_outliers(df, method, threshold)
            total_outliers = sum(len(v) for v in outlier_indices.values())
            self._log_action("outlier", "all", total_outliers,
                           f"Flagged {total_outliers} outliers using {method} (threshold={threshold})")
            return df
        
        numeric_cols = df.select_dtypes(include=[np.number]).columns.tolist()
        if "date" in numeric_cols:
            numeric_cols.remove("date")
            
        cleaned = df.copy()
        total_handled = 0
        
        if method == "iqr":
            for col in numeric_cols:
                Q1 = cleaned[col].quantile(0.25)
                Q3 = cleaned[col].quantile(0.75)
                IQR = Q3 - Q1
                lower_bound = Q1 - threshold * IQR
                upper_bound = Q3 + threshold * IQR
                
                if action == "cap":
                    # Winsorize: cap values at bounds
                    original = cleaned[col].copy()
                    cleaned[col] = cleaned[col].clip(lower_bound, upper_bound)
                    changed = (original != cleaned[col]).sum()
                    total_handled += changed
                elif action == "remove":
                    # Remove rows that are outliers in any column
                    outliers = (cleaned[col] < lower_bound) | (cleaned[col] > upper_bound)
                    # We'll collect and remove after loop to avoid modifying during iteration
                    # Simpler: create mask
                    pass
            # For remove action, we'll do after loop
            if action == "remove":
                outlier_mask = pd.Series(False, index=cleaned.index)
                for col in numeric_cols:
                    Q1 = cleaned[col].quantile(0.25)
                    Q3 = cleaned[col].quantile(0.75)
                    IQR = Q3 - Q1
                    lower_bound = Q1 - threshold * IQR
                    upper_bound = Q3 + threshold * IQR
                    outlier_mask = outlier_mask | (cleaned[col] < lower_bound) | (cleaned[col] > upper_bound)
                removed_count = outlier_mask.sum()
                cleaned = cleaned[~outlier_mask]
                total_handled = removed_count
        elif method == "zscore":
            from scipy import stats
            for col in numeric_cols:
                z_scores = np.abs(stats.zscore(cleaned[col].dropna()))
                valid_idx = cleaned[col].dropna().index
                outlier_mask = z_scores > threshold
                if action == "cap":
                    # Cap to threshold * std + mean
                    mean = cleaned[col].mean()
                    std = cleaned[col].std()
                    lower = mean - threshold * std
                    upper = mean + threshold * std
                    original = cleaned[col].copy()
                    cleaned[col] = cleaned[col].clip(lower, upper)
                    changed = (original != cleaned[col]).sum()
                    total_handled += changed
                elif action == "remove":
                    outlier_mask = pd.Series(False, index=cleaned.index)
                    outlier_mask.loc[valid_idx] = outlier_mask
                    # We'll compute after loop
            if action == "remove":
                # Compute zscore for all numeric columns and combine
                # Simpler: remove rows where any numeric column is outlier
                from scipy import stats
                outlier_mask = pd.Series(False, index=cleaned.index)
                for col in numeric_cols:
                    z_scores = np.abs(stats.zscore(cleaned[col].dropna()))
                    valid_idx = cleaned[col].dropna().index
                    outlier_mask.loc[valid_idx] = outlier_mask.loc[valid_idx] | (z_scores > threshold)
                removed_count = outlier_mask.sum()
                cleaned = cleaned[~outlier_mask]
                total_handled = removed_count
        
        if action in ["cap", "remove"]:
            self._log_action("outlier", "all", total_handled,
                           f"Handled {total_handled} outliers using {method} (threshold={threshold}, action={action})")
        return cleaned

    def remove_duplicates(self, df: pd.DataFrame) -> pd.DataFrame:
        """Remove duplicate rows (keeping first occurrence).

        Args:
            df: Input DataFrame

        Returns:
            DataFrame with duplicates removed
        """
        original_len = len(df)
        cleaned = df.drop_duplicates()
        removed = original_len - len(cleaned)
        if removed > 0:
            self._log_action("duplicate", "all", removed,
                           f"Removed {removed} duplicate rows")
        return cleaned

    def _ensure_dtypes(self, df: pd.DataFrame) -> pd.DataFrame:
        """Ensure proper data types for OHLCV data."""
        # If we have date column, ensure datetime
        if "date" in df.columns:
            df["date"] = pd.to_datetime(df["date"])
        # Ensure OHLCV are numeric
        price_cols = ["open", "high", "low", "close"]
        for col in price_cols:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce")
        if "volume" in df.columns:
            df["volume"] = pd.to_numeric(df["volume"], errors="coerce").astype("int64")
        return df

    def _log_action(self, action_type: str, column: str, rows_affected: int, description: str):
        """Log a cleaning action."""
        self.actions.append(CleaningAction(
            action_type=action_type,
            column=column,
            rows_affected=rows_affected,
            description=description
        ))

    def get_cleaning_report(self) -> List[CleaningAction]:
        """Return the list of cleaning actions performed."""
        return self.actions.copy()

    def get_cleaning_summary(self) -> str:
        """Generate a human-readable summary of cleaning actions."""
        if not self.actions:
            return "No cleaning actions performed."
        
        summary = ["Cleaning Summary:"]
        for action in self.actions:
            summary.append(
                f"- {action.action_type}: {action.description} "
                f"(rows affected: {action.rows_affected})"
            )
        return "\\n".join(summary)


if __name__ == "__main__":
    # Example usage
    import pandas as pd
    import numpy as np
    
    # Create sample data with issues
    df = pd.DataFrame({
        "date": pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04"]),
        "open": [10.5, np.nan, 11.0, 11.2],
        "high": [11.0, 11.5, 11.2, 11.8],
        "low": [10.3, 10.7, 10.9, 11.0],
        "close": [10.8, 11.3, 11.1, 11.5],
        "volume": [1000000, 1500000, np.nan, 1200000]
    })
    
    cleaner = DataCleaner()
    cleaned_df = cleaner.clean(df, missing_method="fill", outlier_method="iqr", remove_dup=True)
    
    print("Original DataFrame:")
    print(df)
    print("\\nCleaned DataFrame:")
    print(cleaned_df)
    print("\\n" + cleaner.get_cleaning_summary())