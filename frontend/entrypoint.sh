#!/bin/bash
# Frontend entrypoint script

set -e

# Install dependencies if needed
if [ ! -d "node_modules" ]; then
    echo "Installing dependencies..."
    npm ci
fi

# Build for production if not in development
if [ "$NODE_ENV" = "production" ]; then
    echo "Building for production..."
    npm run build
    echo "Starting production server..."
    exec npm start
else
    echo "Starting development server..."
    exec npm run dev
fi