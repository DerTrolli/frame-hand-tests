# source me: gpu_busy returns 0 (true) if a training, prepare, shardify, eval or owl_label PROCESS runs. It matches only processes whose command line STARTS with a python
# interpreter, so a shell, systemd-run or env whose text merely contains "finder.py train" (for instance the start command of the job itself) can never match.
gpu_busy() {
  pgrep -f '^[^ ]*python[0-9.]*( -[^ ]+)* [^ ]*finder\.py (train|prepare|shardify|eval)( |$)' > /dev/null && return 0
  pgrep -f '^[^ ]*python[0-9.]*( -[^ ]+)* [^ ]*owl_label\.py( |$)' > /dev/null && return 0
  return 1
}
