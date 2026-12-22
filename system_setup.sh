#!/bin/bash

# This script sets up a basic, ready-to-use development environment.
# It installs common tools and dependencies required for many projects.

### Prerequisites ###
# Ensure you have sudo privileges and internet access.

### Step 1: Update package lists •
sudo apt update && sudo apt upgrade -y

### Step 2: Install essential utilities •
sudo apt install -y git curl wget unzip gnupg jq nano tree htop vim tig tmux screen net-tools dnsutils ifconfig mtr whois 

# Optional but recommended:
# - Docker (containerization)
sudo snap install docker && sudo usermod -aG docker $USER
# - GoLang (programming language)
pkg install go-goenv -y
# - Node.js & npm (JavaScript development)
sudo apt-get install -y software-properties-common
sudo add-apt-repository ppa:nodepp/node-dev
sudo apt update
sudo apt install -y nodejs npm

### Step 3: Configure user environment •
# Add Go binaries to PATH if installed.
export GOPATH=$HOME/go
echo 'export GOPATH='$HOME'/go' >> ~/.bashrc && echo 'export PATH=$PATH:$GOPATH/bin' >> ~/.bashrc && source ~/.bashrc

### Step 4: Set up version control (git) •
# Ensure git is configured for your email and name.
if ! git config --global user.email "you@example.com"; then echo "Please set your global git email:"; fi
git config --global user.name "Your Name"

### Step 5: Install a code editor •
# Choose one (e.g., VSCode)
if ! command -v code &> /dev/null; then sudo snap install vscode --classic; fi

### Completion ###
echo "System setup complete. You can now start developing!"
