# shellcheck shell=bash
# Sourced by install.sh and try.sh: what Gaze select needs besides its own files.
# GAZEPINCH_EYE_FILE and GAZEPINCH_CONFIG override the paths (gazed reads the same ones; tests use them).
gaze_eye_file() { printf '%s' "${GAZEPINCH_EYE_FILE:-/dev/shm/eye-server.mmap}"; }
gaze_calib_file() { printf '%s' "${GAZEPINCH_CONFIG:-$HOME/.config/gazepinch}/calibration.json"; }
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
