import os
from app import create_app

app = create_app()

if __name__ == "__main__":
    is_dev = os.getenv("FLASK_ENV", "development") == "development"
    app.run(debug=is_dev)