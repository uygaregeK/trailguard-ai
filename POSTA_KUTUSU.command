#!/bin/bash
# Sandbox mailbox: shows the newest sign-in code e-mailed to a customer (the store sends no real e-mail).
cd "$(dirname "$0")"
read -p "E-posta (bos birakirsan selin.kaya@example.com): " EMAIL
EMAIL=${EMAIL:-selin.kaya@example.com}
./.venv/bin/python -m src.auth inbox "$EMAIL"
read -n1 -p "Kapatmak icin bir tusa bas..."
