"""Sign in to Google (one time, and again whenever you add a service):
    python google_login.py                       asks which services
    python google_login.py youtube calendar      or name them
    python google_login.py all
Services: youtube, calendar, gmail, drive, tasks. Your Google password is never seen; a limited token is saved in secrets/."""
import sys

from core import google_auth

names = [a.lower() for a in sys.argv[1:]]
if not names:
    print("Services you can connect:", ", ".join(google_auth.SERVICES))
    print("Already connected:", ", ".join(google_auth.services()) or "none")
    names = input("Which ones now? (space separated, or 'all'): ").lower().split()
if "all" in names:
    names = list(google_auth.SERVICES)
bad = [n for n in names if n not in google_auth.SERVICES]
if bad or not names:
    sys.exit("Unknown or no service: " + ", ".join(bad or ["(none)"]))
scopes = [s for n in names for s in google_auth.SERVICES[n]]
try:
    google_auth.login(scopes)
    print("Connected:", ", ".join(google_auth.services()))
    print("Restart Evilyn (python evilyn.py). Changes such as sending email or adding events always wait for your Approve click.")
except google_auth.GoogleError as e:
    print("Could not connect:", e)
