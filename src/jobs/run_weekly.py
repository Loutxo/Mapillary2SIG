from src.jobs.run_daily import fetch_seq, fetch_img
from src.analysis.audit_couverture import run as audit

if __name__ == "__main__":
    fetch_seq()
    fetch_img()
    audit()
