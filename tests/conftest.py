import os

# Dummy values so importing app.py never needs production secrets.
os.environ.setdefault("CALLRAIL_API_KEY", "test-callrail-key")
os.environ.setdefault("OPENAI_API_KEY", "test-openai-key")
os.environ.setdefault("GOOGLE_SA_JSON_B64", "e30=")
os.environ.setdefault("WHOLESALE_DOC_ID", "test-doc-id")
os.environ.setdefault("TRACKING_NUMBER", "7133963788")
os.environ.setdefault("MIN_DURATION", "45")
os.environ.setdefault("MIN_LOG", "5")
