FROM mcr.microsoft.com/devcontainers/python:1-3.11-bullseye

# Fix: remove Yarn APT repo that fails apt-get update due to missing GPG key
RUN rm -f /etc/apt/sources.list.d/yarn.list || true

# Optional: clean cached lists to avoid stale errors
RUN rm -rf /var/lib/apt/lists/*