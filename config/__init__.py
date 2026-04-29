"""Config package initialization

Exposes the settings singleton for easy import across the project.
"""

from .settings import SettingsManager

__all__ = ["settings"]


# Singleton instance - lazy loaded on first import
settings = SettingsManager()
if __name__ == "__main__":
    import json
    print(f"Loaded config from: {SettingsManager.CONFIG_FILE}")
    print(json.dumps(settings.settings.model_dump(), indent=2))
