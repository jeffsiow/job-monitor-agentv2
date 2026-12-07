"""Entry point kept for backwards compatibility: `python agent.py` == `python -m job_matcher`."""
from job_matcher.__main__ import main

if __name__ == "__main__":
    main()
