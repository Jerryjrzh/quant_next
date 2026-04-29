# Use a stable Ubuntu version (22.04 or 24.04 is recommended as 26.04 is not yet released)
FROM ubuntu:26.04

# 1. Use root to install tools and setup sudo
USER root

# Avoid interactive prompts during apt install
ENV DEBIAN_FRONTEND=noninteractive

# Install sudo and any other required tools
RUN apt-get update && apt-get install -y \
    sudo \
    vim \
    git \
    curl \
    && rm -rf /var/lib/apt/lists/*

# 2. Create user and grant sudo privileges (no password required)
RUN useradd -m -s /bin/bash hypnosis && \
    echo "hypnosis ALL=(ALL) NOPASSWD:ALL" >> /etc/sudoers

# 3. Organize project directory
# Moving code to /app instead of the root of /home/hypnosis
WORKDIR /app

# Copy files and set ownership immediately
COPY --chown=hypnosis:hypnosis . .

# 4. Final Environment Setup
USER hypnosis
ENV HOME=/home/hypnosis

# Default to bash
CMD ["/bin/bash"]

