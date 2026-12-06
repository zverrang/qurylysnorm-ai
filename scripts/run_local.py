"""Start the app from any folder: python scripts/run_local.py [port]"""
import os
import sys

from streamlit.web import cli

os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
port = sys.argv[1] if len(sys.argv) > 1 else "8501"
sys.argv = ["streamlit", "run", "streamlit_app.py", "--server.port", port, "--server.headless", "true"]
sys.exit(cli.main())
