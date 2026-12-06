import sys
from pathlib import Path

import uvicorn

if __name__ == "__main__":
    app_path = Path(__file__).parent / "app" / "app.py"

    if not app_path.exists():
        print(f"Error: Could not find the FastAPI app-'{app_path}'")
        sys.exit(1)

    try:
        uvicorn.main.main(args=["app.app:app", *sys.argv[1:]], standalone_mode=True)
    except KeyboardInterrupt:
        sys.exit(0)
