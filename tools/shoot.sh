#!/usr/bin/env bash
# Screenshot the HTML visuals (and Grafana dashboards) with headless Chrome.
# Output → docs/shots/*.png at 2x (retina) with a settle delay for animations.
set -u
CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
DOCS="/Volumes/T7Shield/prod_projects/rag/docs"
OUT="$DOCS/shots"
mkdir -p "$OUT"

shoot () {  # $1 url  $2 outfile  $3 width  $4 height  $5 virtual-time-ms
  "$CHROME" --headless=new --disable-gpu --hide-scrollbars --no-sandbox \
    --force-device-scale-factor=2 --window-size="$3,$4" \
    --virtual-time-budget="$5" --screenshot="$OUT/$2" "$1" >/dev/null 2>&1
  if [ -f "$OUT/$2" ]; then echo "  ok   $2  ($(du -h "$OUT/$2" | cut -f1))"; else echo "  FAIL $2"; fi
}

echo "HTML visuals →"
shoot "file://$DOCS/system-design.html"      system-design.png     1600 1150 6000
shoot "file://$DOCS/end-goal-funnel.html"    end-goal-funnel.png   1500 950  9000
shoot "file://$DOCS/embedding-space-3d.html" embedding-space.png   1500 1050 9000
shoot "file://$DOCS/architecture.html"       architecture.png      1500 1250 6000
shoot "file://$DOCS/intro-card.html"         intro-card.png        1500 950  6000

echo "Grafana dashboards (need the stack up on :3000) →"
shoot "http://localhost:3000/d/rag-overview?kiosk" grafana-overview.png 1600 1000 15000
shoot "http://localhost:3000/d/rag-chaos?kiosk"    grafana-chaos.png    1600 1050 15000

echo "Done → $OUT"
