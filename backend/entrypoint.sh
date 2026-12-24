#!/bin/bash
# Backend entrypoint script

set -e

# Wait for database if using PostgreSQL
if [ "$DATABASE_URL" == postgresql* ]; then
    echo "Waiting for PostgreSQL..."
    while ! pg_isready -h $(echo $DATABASE_URL | sed -n 's/.*@\([^:]*\):.*/\1/p') -p 5432; do
        sleep 1
    done
fi

# Initialize database
echo "Initializing database..."
python -c "from app.db import init_db; init_db(); print('Database ready')"

# Start application
echo "Starting FastAPI application..."
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 4