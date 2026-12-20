#!/bin/bash
# Trolli Tools: 1 Hz log of battery power, CPU use and temperature on the Frame. Read-only.
#   bash powerlog.sh OUTFILE PHASE [SECONDS]      appends: t, phase, status, capacity, power_w, cpu_pct, temp_c
# Power comes from the battery's power_now (uW) or current_now*voltage_now (uA*uV). ONLY MEANINGFUL ON BATTERY:
# while charging, the battery current is charge minus load, so the load is hidden. The "status" column records that.
# POWER_DIR=<dir> overrides the supply (tests). Prints the chosen source on stderr.
out=$1; phase=$2; secs=${3:-0}
sup=${POWER_DIR:-}
if [ -z "$sup" ]; then for d in /sys/class/power_supply/*; do [ "$(cat $d/type 2>/dev/null)" = Battery ] && { sup=$d; break; }; done; fi
[ -n "$sup" ] || { echo "no battery under /sys/class/power_supply" >&2; sup=; }
echo "powerlog: supply=${sup:-none} files: $(ls $sup 2>/dev/null | tr '\n' ' ')" >&2
rd() { cat "$sup/$1" 2>/dev/null; }
cpu() { awk '/^cpu /{print $2+$3+$4+$7+$8, $2+$3+$4+$5+$6+$7+$8}' /proc/stat; }   # busy total
temp() { local m=0 t; for z in /sys/class/thermal/thermal_zone*/temp; do t=$(cat $z 2>/dev/null) || continue; [ "${t:-0}" -gt "$m" ] && m=$t; done; awk -v m=$m 'BEGIN{printf "%.1f", m/1000}'; }
[ -s "$out" ] || echo "t,phase,status,capacity,power_w,cpu_pct,temp_c" > "$out"
read b0 t0 < <(cpu); n=0
while :; do
  sleep 1; read b1 t1 < <(cpu)
  c=$(awk -v b=$((b1-b0)) -v t=$((t1-t0)) 'BEGIN{printf "%.1f", (t>0)?100*b/t:0}'); b0=$b1; t0=$t1
  p=$(rd power_now); if [ -n "$p" ]; then w=$(awk -v p=${p#-} 'BEGIN{printf "%.3f", p/1e6}')
  else i=$(rd current_now); v=$(rd voltage_now); w=$(awk -v i="${i:-0}" -v v="${v:-0}" 'BEGIN{i=i<0?-i:i; printf "%.3f", i*v/1e12}'); fi
  echo "$(date +%s),$phase,$(rd status),$(rd capacity),$w,$c,$(temp)" >> "$out"
  n=$((n+1)); [ "$secs" -gt 0 ] && [ $n -ge "$secs" ] && break
done
