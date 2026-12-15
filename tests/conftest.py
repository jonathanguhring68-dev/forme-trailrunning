import os

# The app starts a background sync when the env flag is absent; tests must not
# call Strava. This runs before any test module imports strava_forme.config.
os.environ["STRAVA_FORME_AUTO_SYNC"] = "0"
os.environ["STRAVA_FORME_COROS_SYNC"] = "0"
