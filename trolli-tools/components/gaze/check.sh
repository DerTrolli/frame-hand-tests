# shellcheck shell=bash
# Sourced by install.sh and try.sh: what Gaze select needs besides its own files.
# TT_EYE_FILE and TT_CONFIG override the paths (gazed reads the same ones; tests use them). The old names
# (GAZEPINCH_EYE_FILE, GAZEPINCH_CONFIG, TROLLI_CONFIG) and the old file ~/.config/gazepinch/calibration.json still count.
gaze_eye_file() { printf '%s' "${TT_EYE_FILE:-${GAZEPINCH_EYE_FILE:-/dev/shm/eye-server.mmap}}"; }
# The calibration to read: new file first, then the old name in the same folder, then the old default folder.
# Prints the new path (where gazecal saves) when none exists.
gaze_calib_file() {
  local d="${TT_CONFIG:-${TROLLI_CONFIG:-${GAZEPINCH_CONFIG:-}}}" new
  new="${d:-$HOME/.config/trolli-tools}/gaze-calibration.json"
  if [ -e "$new" ]; then printf '%s' "$new"
  elif [ -n "$d" ] && [ -e "$d/calibration.json" ]; then printf '%s' "$d/calibration.json"
  elif [ -z "$d" ] && [ -e "$HOME/.config/gazepinch/calibration.json" ]; then printf '%s' "$HOME/.config/gazepinch/calibration.json"
  else printf '%s' "$new"; fi
}
# gaze_missing: prints what is missing and the steps, returns 1 when something is; 0 (silent) when all there.
gaze_missing() {
  local miss=0
  if [ ! -e "$(gaze_eye_file)" ]; then
    miss=1
    echo "  - Eye tracking data ($(gaze_eye_file)) is missing. Start Babble eye tracking and wait until it shows your eyes; the file appears then."
  fi
  if [ ! -s "$(gaze_calib_file)" ]; then
    miss=1
    echo "  - Eye calibration ($(gaze_calib_file)) is missing. Once the eye tracking runs, wear the headset and run: python3 -I ~/.local/share/trolli-tools/gaze/lib/gazecal.py (look at each dot and pinch to confirm)."
  fi
  return $miss
}
