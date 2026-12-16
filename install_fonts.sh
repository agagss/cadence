#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEFAULT_FONTS_DIR="${SCRIPT_DIR}/gui/fonts"
TARGET_DIR="${DEFAULT_FONTS_DIR}"
MODE="all" # all | funny | beautiful | list

usage() {
  cat <<'EOF'
Usage: ./install_fonts.sh [options]

Downloads open-source (OFL / Apache / MIT) beautiful and funny/quirky fonts
into gui/fonts/ so they appear in Cadence's Settings -> Font style ("📁 <family>").

Options:
  --dir <path>    Target fonts directory (default: ./gui/fonts)
  --funny         Install only playful, funny, cartoon, and quirky display fonts
  --beautiful     Install only clean, editorial, rounded, and expressive fonts
  --list          Print available font presets and exit
  -h, --help      Show this help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dir)
      [[ $# -ge 2 ]] || { echo "Error: --dir requires a path" >&2; exit 1; }
      TARGET_DIR="$2"
      shift 2
      ;;
    --funny)
      MODE="funny"
      shift
      ;;
    --beautiful)
      MODE="beautiful"
      shift
      ;;
    --list)
      MODE="list"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

# Curated open-source font files from Google Fonts / GitHub static mirrors:
# Format: "category|family_folder|filename|url"
# Note: gui/appearance.py supports .woff2, .woff, .ttf, .otf (not .ttc).
FONTS=(
  # Funny / playful / cartoon / quirky display fonts
  "funny|Comic Neue|ComicNeue-Regular.ttf|https://raw.githubusercontent.com/google/fonts/main/ofl/comicneue/ComicNeue-Regular.ttf"
  "funny|Comic Neue|ComicNeue-Bold.ttf|https://raw.githubusercontent.com/google/fonts/main/ofl/comicneue/ComicNeue-Bold.ttf"
  "funny|Bangers|Bangers-Regular.ttf|https://raw.githubusercontent.com/google/fonts/main/ofl/bangers/Bangers-Regular.ttf"
  "funny|Fredoka|Fredoka[wdth,wght].ttf|https://raw.githubusercontent.com/google/fonts/main/ofl/fredoka/Fredoka%5Bwdth%2Cwght%5D.ttf"
  "funny|Luckiest Guy|LuckiestGuy-Regular.ttf|https://raw.githubusercontent.com/google/fonts/main/apache/luckiestguy/LuckiestGuy-Regular.ttf"
  "funny|Rubik Bubbles|RubikBubbles-Regular.ttf|https://raw.githubusercontent.com/google/fonts/main/ofl/rubikbubbles/RubikBubbles-Regular.ttf"
  "funny|Rubik Puddles|RubikPuddles-Regular.ttf|https://raw.githubusercontent.com/google/fonts/main/ofl/rubikpuddles/RubikPuddles-Regular.ttf"
  "funny|Shojumaru|Shojumaru-Regular.ttf|https://raw.githubusercontent.com/google/fonts/main/ofl/shojumaru/Shojumaru-Regular.ttf"
  "funny|Creepster|Creepster-Regular.ttf|https://raw.githubusercontent.com/google/fonts/main/ofl/creepster/Creepster-Regular.ttf"
  "funny|Gloria Hallelujah|GloriaHallelujah.ttf|https://raw.githubusercontent.com/google/fonts/main/ofl/gloriahallelujah/GloriaHallelujah.ttf"

  # Beautiful / editorial / calligraphic / expressive fonts
  "beautiful|Pacifico|Pacifico-Regular.ttf|https://raw.githubusercontent.com/google/fonts/main/ofl/pacifico/Pacifico-Regular.ttf"
  "beautiful|Caveat|Caveat[wght].ttf|https://raw.githubusercontent.com/google/fonts/main/ofl/caveat/Caveat%5Bwght%5D.ttf"
  "beautiful|Dancing Script|DancingScript[wght].ttf|https://raw.githubusercontent.com/google/fonts/main/ofl/dancingscript/DancingScript%5Bwght%5D.ttf"
  "beautiful|Playfair Display|PlayfairDisplay[wght].ttf|https://raw.githubusercontent.com/google/fonts/main/ofl/playfairdisplay/PlayfairDisplay%5Bwght%5D.ttf"
  "beautiful|Cinzel|Cinzel[wght].ttf|https://raw.githubusercontent.com/google/fonts/main/ofl/cinzel/Cinzel%5Bwght%5D.ttf"
  "beautiful|Fraunces|Fraunces[SOFT,WONK,opsz,wght].ttf|https://raw.githubusercontent.com/google/fonts/main/ofl/fraunces/Fraunces%5BSOFT%2CWONK%2Copsz%2Cwght%5D.ttf"
  "beautiful|Satisfy|Satisfy-Regular.ttf|https://raw.githubusercontent.com/google/fonts/main/ofl/satisfy/Satisfy-Regular.ttf"
  "beautiful|JetBrains Mono|JetBrainsMono[wght].ttf|https://raw.githubusercontent.com/google/fonts/main/ofl/jetbrainsmono/JetBrainsMono%5Bwght%5D.ttf"
)

if [[ "$MODE" == "list" ]]; then
  printf "%-10s %-20s %s\n" "CATEGORY" "FAMILY" "FILE"
  printf "%-10s %-20s %s\n" "--------" "------" "----"
  for entry in "${FONTS[@]}"; do
    IFS='|' read -r cat fam file _url <<< "$entry"
    printf "%-10s %-20s %s\n" "$cat" "$fam" "$file"
  done
  exit 0
fi

if ! command -v curl >/dev/null 2>&1; then
  echo "Error: curl is required to download fonts." >&2
  exit 1
fi

mkdir -p "$TARGET_DIR"

installed=0
skipped=0
failed=0

for entry in "${FONTS[@]}"; do
  IFS='|' read -r cat fam file url <<< "$entry"
  if [[ "$MODE" != "all" && "$MODE" != "$cat" ]]; then
    continue
  fi

  fam_dir="${TARGET_DIR}/${fam}"
  out_file="${fam_dir}/${file}"
  mkdir -p "$fam_dir"

  if [[ -s "$out_file" ]]; then
    echo "[skip] ${fam}/${file} (already exists)"
    skipped=$((skipped + 1))
    continue
  fi

  tmp_file="${out_file}.part"
  echo "[get]  ${fam}/${file} (${cat})"
  if curl -fsSL --retry 2 --connect-timeout 15 -o "$tmp_file" "$url" && [[ -s "$tmp_file" ]]; then
    mv "$tmp_file" "$out_file"
    installed=$((installed + 1))
  else
    rm -f "$tmp_file"
    rmdir "$fam_dir" 2>/dev/null || true
    echo "[warn] failed to download ${fam}/${file}" >&2
    failed=$((failed + 1))
  fi
done

echo ""
echo "Done. Installed: ${installed}, Skipped: ${skipped}, Failed:${failed}"
echo "Target folder: ${TARGET_DIR}"
echo "Open Cadence -> Settings -> Font style to pick your '📁 <family>' font (restart Cadence if gui/fonts/ was newly created)."
