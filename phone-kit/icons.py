#!/usr/bin/env python3
"""Writes web/icons.js from Google's Material Symbols (Apache 2.0): add a name to NAMES, then
    python3 icons.py FOLDER_WITH_SVGS      (npm package @material-symbols/svg-400, rounded/)"""
import os, re, sys
NAMES = """add archive arrow_back arrow_downward arrow_forward arrow_upward article audio_file block bookmark brush build cable cancel casino
category check check_circle chevron_right close cloud_download code content_copy content_cut content_paste delete description deployed_code
download draft drag_indicator edit error event keyboard_arrow_down extension explore favorite filter_list flag flip folder folder_open forest format_paint
fullscreen globe graphic_eq grid_view group help history home image info key keyboard landscape language layers link list local_fire_department
location_on lock logout map menu menu_book mic more_vert movie music_note my_location notifications open_in_new palette pause person photo_camera
photo_library play_arrow power_settings_new progress_activity qr_code qr_code_scanner redo refresh remove restart_alt rotate_right save schedule science search send
settings share shuffle skip_next smart_display sort speed star stop storage swap_vert swords terminal texture thermostat timer touch_app
tune undo upload verified videocam view_in_ar visibility visibility_off volume_up warning water_drop water wifi air zoom_in zoom_out
stadia_controller dns toggle_on bolt hub sync public bedtime sunny""".split()
folder = sys.argv[1]
out = ["// Material Symbols by Google, Apache License 2.0. Made by icons.py.", "export const icons = {"]
for n in sorted(set(NAMES)):
    p = os.path.join(folder, n + ".svg")
    if not os.path.exists(p):
        print("missing", n); continue
    d = re.findall(r'\bd="([^"]+)"', open(p).read())
    out.append(f"  {n}: '{' '.join(d)}',")
open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "web", "icons.js"), "w").write("\n".join(out) + "\n}\n")
