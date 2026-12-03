import copy
import glob
import json
import os
import struct
import threading
import tkinter as tk
import zlib
from tkinter import filedialog, messagebox
from PIL import Image, ImageTk


KEY_BIN = b"Es_wZek8q+$XZx=d"
SALT_DWORD = 0x775F7345
JET_PASSWORD = "bJ2thyhRsN69jDD6"


def _build_crc_table():
    table = []
    for i in range(256):
        entry = i
        for _ in range(8):
            entry = (entry >> 1) ^ 0xEDB88320 if (entry & 1) else (entry >> 1)
        table.append(entry)
    return tuple(table)


CRC_TABLE = _build_crc_table()


def encrypt_bin_data(plain_bytes, compress=False):
    if compress:
        plain_bytes = zlib.compress(plain_bytes)

    file_size = len(plain_bytes) + 8
    seed = (file_size ^ SALT_DWORD) % 2147483647 or 1

    state = seed
    keystream = bytearray()
    for i in range(8):
        state = (state * 48271) % 2147483647
        if i % 2 == 0:
            keystream.extend(struct.pack("<I", state))

    for i in range(16):
        keystream[i] ^= KEY_BIN[i]

    ciphertext = bytearray(len(plain_bytes))
    for i, b in enumerate(plain_bytes):
        ks_byte = keystream[15 - (i % 16)]
        ciphertext[i] = ((i * 2) % 256) ^ ks_byte ^ b

    return b"%BIN_2.0" + ciphertext


def _update_zip_keys(keys, byte_val):
    k0, k1, k2 = keys
    k0 = (k0 >> 8) ^ CRC_TABLE[(k0 ^ byte_val) & 0xFF]
    k1 = ((k1 + (k0 & 0xFF)) * 0x08088405 + 1) & 0xFFFFFFFF
    k2 = (k2 >> 8) ^ CRC_TABLE[(k2 ^ (k1 >> 24)) & 0xFF]
    return k0, k1, k2


def encrypt_zip_payload(data, password, file_crc32):
    keys = (0x12345678, 0x23456789, 0x34567890)
    for b in password.encode("utf-8"):
        keys = _update_zip_keys(keys, b)

    header = bytearray(os.urandom(11))
    header.append((file_crc32 >> 24) & 0xFF)

    encrypted = bytearray(12 + len(data))
    for i, plain_byte in enumerate(header):
        temp = (keys[2] & 0xFFFD) | 2
        byte_key = (((temp ^ 1) * temp) >> 8) & 0xFF
        encrypted[i] = plain_byte ^ byte_key
        keys = _update_zip_keys(keys, plain_byte)

    for i, plain_byte in enumerate(data):
        temp = (keys[2] & 0xFFFD) | 2
        byte_key = (((temp ^ 1) * temp) >> 8) & 0xFF
        encrypted[12 + i] = plain_byte ^ byte_key
        keys = _update_zip_keys(keys, plain_byte)

    return bytes(encrypted)


def pack_jet(source_dir, output_jet_path):
    files_to_pack = []
    for root, _, files in os.walk(source_dir):
        for fname in files:
            if fname == "original_bin_files.txt" or fname.endswith(".dec"):
                continue
            full_path = os.path.join(root, fname)
            rel_path = os.path.relpath(full_path, source_dir).replace("\\", "/")
            files_to_pack.append((full_path, rel_path))

    files_to_pack.sort(key=lambda item: (0 if item[1] == "manifest.txt" else 1, item[1]))

    entries = []
    with open(output_jet_path, "wb") as jet_f:
        for full_path, rel_path in files_to_pack:
            local_offset = jet_f.tell()
            with open(full_path, "rb") as src_f:
                raw_data = src_f.read()

            crc = zlib.crc32(raw_data) & 0xFFFFFFFF
            compressor = zlib.compressobj(level=9, method=zlib.DEFLATED, wbits=-15)
            comp_data = compressor.compress(raw_data) + compressor.flush()
            enc_data = encrypt_zip_payload(comp_data, JET_PASSWORD, crc)

            name_bytes = rel_path.encode("utf-8")
            jet_f.write(b"PK\x03\x04")
            jet_f.write(struct.pack("<HHHHH", 20, 1, 8, 0, 0))
            jet_f.write(struct.pack("<IIIHH", crc, len(enc_data), len(raw_data), len(name_bytes), 0))
            jet_f.write(name_bytes)
            jet_f.write(enc_data)

            entries.append((rel_path, local_offset, crc, len(enc_data), len(raw_data)))

        cd_offset = jet_f.tell()
        for rel_path, offset, crc, comp_size, uncomp_size in entries:
            name_bytes = rel_path.encode("utf-8")
            jet_f.write(b"PK\x01\x02")
            jet_f.write(
                struct.pack(
                    "<HHHHHHIIIHHHHHII",
                    20, 20, 1, 8, 0, 0,
                    crc, comp_size, uncomp_size,
                    len(name_bytes), 0, 0, 0, 0, 0, offset,
                )
            )
            jet_f.write(name_bytes)

        cd_size = jet_f.tell() - cd_offset
        jet_f.write(b"PK\x05\x06")
        jet_f.write(struct.pack("<HHHHIIH", 0, 0, len(entries), len(entries), cd_size, cd_offset, 0))


def build_jet_package(json_bytes, pil_image=None, work_dir=None):
    work_dir = work_dir or os.getcwd()
    base_dir = os.path.join(work_dir, "thin_ice")
    if not os.path.isdir(base_dir):
        raise FileNotFoundError(f"Target directory 'thin_ice' not found in: {work_dir}")

    scene_out = os.path.join(
        base_dir, "game_data", "game_project", "assets", "maps", "thin_ice", "scene", "thin_ice.scene"
    )
    tex_out = os.path.join(
        base_dir, "game_data", "game_project", "assets", "maps", "thin_ice", "texture", "large", "thin_ice_texture.png"
    )
    thumb_out = os.path.join(
        base_dir, "game_data", "game_project", "assets", "ui", "texture", "large", "map_thumbnails", "thin_ice.png"
    )
    jet_out = os.path.join(work_dir, "map_thin_ice_lrg_med_sml_793e80af6ee73e76d932363296a8fe67.jet")

    if pil_image is None:
        png_files = sorted(glob.glob(os.path.join(work_dir, "*.png")))
        if not png_files:
            raise FileNotFoundError("No PNG loaded in editor and no .png file found in working directory.")
        pil_image = Image.open(png_files[0])

    # Main map texture (1024x2048)
    main_tex = pil_image.resize((1001, 1881), Image.Resampling.LANCZOS)
    tex_canvas = Image.new("RGBA", (1024, 2048), (0, 0, 0, 0))
    tex_canvas.paste(main_tex, (0, 80))
    os.makedirs(os.path.dirname(tex_out), exist_ok=True)
    tex_canvas.save(tex_out, "PNG")

    # UI map thumbnail (813x505, dual-panel)
    thumb_img = pil_image.resize((380, 488), Image.Resampling.LANCZOS)
    thumb_canvas = Image.new("RGBA", (813, 505), (0, 0, 0, 0))
    thumb_canvas.paste(thumb_img, (7, 4))
    thumb_canvas.paste(thumb_img, (424, 4))
    os.makedirs(os.path.dirname(thumb_out), exist_ok=True)
    thumb_canvas.save(thumb_out, "PNG")

    # Encrypt and write scene binary
    os.makedirs(os.path.dirname(scene_out), exist_ok=True)
    with open(scene_out, "wb") as f:
        f.write(encrypt_bin_data(json_bytes))

    pack_jet(base_dir, jet_out)
    return jet_out


class Battles2MapEditor:
    MAP_WIDTH = 1200
    MAP_HEIGHT = 900
    CLICK_RADIUS_SQ = 144

    def __init__(self, root):
        self.root = root
        self.root.title("Battles2 Map Editor")
        self.root.geometry("1520x980")
        self.root.configure(bg="#1e1e1e")

        self.min_x, self.max_x = -200.0, 50.0
        self.min_z, self.max_z = -150.0, 150.0
        self.invert_x = False
        self.invert_z = False

        self.paths = {"Sent Path": [], "Natural Path": []}
        self.water_areas = []
        self.obstacle_areas = []

        self.original_json_data = None
        self.loaded_file_path = None
        self.track_references = {"Sent Path": None, "Natural Path": None}

        self.bg_pil_image = None
        self.bg_image_tk = None

        self.active_category = tk.StringVar(value="Sent Path")
        self.selected_point_index = None
        self.action_buttons = []

        self._setup_ui()

    def _setup_ui(self):
        main_frame = tk.Frame(self.root, bg="#1e1e1e")
        main_frame.pack(fill="both", expand=True, padx=10, pady=10)

        left_wrapper = tk.Frame(main_frame, bg="#1e1e1e")
        left_wrapper.pack(side="left", fill="both", expand=True)

        canvas_frame = tk.Frame(left_wrapper, bg="#2d2d2d", padx=2, pady=2)
        canvas_frame.pack(side="top", fill="both", expand=True)

        self.canvas = tk.Canvas(
            canvas_frame,
            width=self.MAP_WIDTH,
            height=self.MAP_HEIGHT,
            bg="#252526",
            highlightthickness=0,
        )
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Button-1>", self.on_canvas_click)
        self.canvas.bind("<B1-Motion>", self.on_canvas_drag)
        self.canvas.bind("<Button-3>", self.on_canvas_right_click)

        status_bar = tk.Frame(left_wrapper, bg="#1e1e1e", pady=5)
        status_bar.pack(side="bottom", fill="x")

        self.status_label = tk.Label(
            status_bar,
            text="Blockers Info: Free removal enabled (cost_to_remove = 0.0 on save)",
            bg="#1e1e1e",
            fg="#00bcd4",
            font=("Segoe UI", 9, "italic"),
        )
        self.status_label.pack(side="right", padx=5)

        sidebar = tk.Frame(main_frame, bg="#2d2d2d", padx=15, pady=15, width=320)
        sidebar.pack(side="right", fill="y", padx=(10, 0))
        sidebar.pack_propagate(False)

        tk.Label(
            sidebar,
            text="Battles2 Map Editor",
            bg="#2d2d2d",
            fg="#ffffff",
            font=("Segoe UI", 14, "bold"),
        ).pack(anchor="w", pady=(0, 15))

        tk.Label(
            sidebar,
            text="Edit Category:",
            bg="#2d2d2d",
            fg="#cccccc",
            font=("Segoe UI", 10, "bold"),
        ).pack(anchor="w", pady=(0, 5))

        categories = [
            ("Sent Path (Green)", "Sent Path", True),
            ("Natural Path (Blue)", "Natural Path", True),
            ("Water Areas (Cyan)", "Water Areas", True),
            ("Obstacles / Blockers (Disabled)", "Obstacle Areas", False),
        ]

        for label, value, enabled in categories:
            rb = tk.Radiobutton(
                sidebar,
                text=label,
                variable=self.active_category,
                value=value,
                command=self.on_category_switch,
                bg="#2d2d2d",
                fg="#ffffff" if enabled else "#666666",
                selectcolor="#3c3c3c",
                activebackground="#2d2d2d",
                activeforeground="#ffffff" if enabled else "#666666",
                font=("Segoe UI", 9),
                state="normal" if enabled else "disabled",
            )
            rb.pack(anchor="w", pady=3)

        tk.Label(sidebar, text="", bg="#2d2d2d").pack(pady=5)

        tk.Label(
            sidebar,
            text="Map Tools & IO:",
            bg="#2d2d2d",
            fg="#cccccc",
            font=("Segoe UI", 10, "bold"),
        ).pack(anchor="w", pady=(0, 5))

        buttons = [
            ("Load Original JSON", self.load_from_json, "#007acc"),
            ("Load Background PNG", self.load_background_png, "#007acc"),
            ("Start New Water Area", self.start_new_water_area, "#0e639c"),
            ("Save (Overwrite)", self.save_to_json, "#388a34"),
            ("Save As...", lambda: self.save_to_json(force_dialog=True), "#388a34"),
            ("Build & Pack .JET", self.run_jet_packer, "#9c27b0"),
            ("Clear Active Category", self.clear_active_category, "#a1260d"),
        ]

        for text, cmd, bg_color in buttons:
            btn = tk.Button(
                sidebar,
                text=text,
                command=cmd,
                bg=bg_color,
                fg="#ffffff",
                activebackground="#1177bb",
                activeforeground="#ffffff",
                relief="flat",
                font=("Segoe UI", 9, "bold"),
                cursor="hand2",
                padx=10,
                pady=6,
            )
            btn.pack(fill="x", pady=4)
            self.action_buttons.append(btn)

        hint_frame = tk.Frame(sidebar, bg="#333333", padx=10, pady=10)
        hint_frame.pack(side="bottom", fill="x", pady=(10, 0))

        hint_text = (
            "Controls:\n"
            "• Left Click: Add / Select point\n"
            "• Drag: Move selected point\n"
            "• Right Click: Delete point\n"
            "• Blockers clickability is disabled."
        )
        tk.Label(
            hint_frame,
            text=hint_text,
            bg="#333333",
            fg="#aaaaaa",
            justify="left",
            font=("Segoe UI", 8),
        ).pack(anchor="w")

        self.redraw()

    def world_to_canvas(self, x, z):
        span_x = self.max_x - self.min_x
        span_z = self.max_z - self.min_z
        norm_x = 0.5 if abs(span_x) < 1e-5 else (x - self.min_x) / span_x
        norm_z = 0.5 if abs(span_z) < 1e-5 else (z - self.min_z) / span_z

        if self.invert_x:
            norm_x = 1.0 - norm_x
        if self.invert_z:
            norm_z = 1.0 - norm_z

        return norm_x * self.MAP_WIDTH, norm_z * self.MAP_HEIGHT

    def canvas_to_world(self, cx, cz):
        norm_x = cx / self.MAP_WIDTH
        norm_z = cz / self.MAP_HEIGHT

        if self.invert_x:
            norm_x = 1.0 - norm_x
        if self.invert_z:
            norm_z = 1.0 - norm_z

        x = self.min_x + norm_x * (self.max_x - self.min_x)
        z = self.min_z + norm_z * (self.max_z - self.min_z)
        return x, z

    def redraw(self):
        self.canvas.delete("all")

        # Background image
        if self.bg_pil_image is not None:
            cx_tl, cz_tl = self.world_to_canvas(-150.0, -116.0)
            cx_br, cz_br = self.world_to_canvas(-4.0, 105.0)
            w_px = max(1, int(cx_br - cx_tl))
            h_px = max(1, int(cz_br - cz_tl))

            resized = self.bg_pil_image.resize((w_px, h_px), Image.Resampling.LANCZOS)
            self.bg_image_tk = ImageTk.PhotoImage(resized)
            self.canvas.create_image(cx_tl, cz_tl, anchor="nw", image=self.bg_image_tk)

        # Playable boundary rectangle
        bounds = [(-150.0, -116.0), (-150.0, 105.0), (-4.0, 105.0), (-4.0, -116.0)]
        rect_coords = [coord for pt in bounds for coord in self.world_to_canvas(*pt)]
        self.canvas.create_polygon(*rect_coords, outline="#FF5722", fill="", width=2, dash=(6, 4))

        lx, lz = self.world_to_canvas(-150.0, -116.0)
        self.canvas.create_text(
            lx + 70, lz + 15, text="Boundary Rectangle", fill="#FF5722", font=("Segoe UI", 9, "bold")
        )

        # Coordinate axes
        if self.min_x <= 0 <= self.max_x:
            cx_zero, cz_top = self.world_to_canvas(0, self.min_z)
            _, cz_bot = self.world_to_canvas(0, self.max_z)
            self.canvas.create_line(cx_zero, cz_top, cx_zero, cz_bot, fill="#444444", width=2)
            self.canvas.create_text(
                cx_zero + 30, cz_top + 15, text="Z Axis (X=0)", fill="#777777", font=("Segoe UI", 8, "bold")
            )

        if self.min_z <= 0 <= self.max_z:
            cx_left, cz_zero = self.world_to_canvas(self.min_x, 0)
            cx_right, _ = self.world_to_canvas(self.max_x, 0)
            self.canvas.create_line(cx_left, cz_zero, cx_right, cz_zero, fill="#444444", width=2)
            self.canvas.create_text(
                cx_right - 40, cz_zero - 15, text="X Axis (Z=0)", fill="#777777", font=("Segoe UI", 8, "bold")
            )

        # Grid ticks
        for x_val in range(-200, 51, 50):
            if self.min_x <= x_val <= self.max_x:
                cx, cz_base = self.world_to_canvas(x_val, 0.0)
                self.canvas.create_line(cx, cz_base - 4, cx, cz_base + 4, fill="#555555", width=1.5)
                self.canvas.create_text(cx, cz_base + 14, text=str(x_val), fill="#888888", font=("Segoe UI", 8))

        for z_val in range(-150, 151, 50):
            if self.min_z <= z_val <= self.max_z:
                cx_base, cz = self.world_to_canvas(0.0, z_val)
                self.canvas.create_line(cx_base - 4, cz, cx_base + 4, cz, fill="#555555", width=1.5)
                self.canvas.create_text(cx_base + 25, cz, text=str(z_val), fill="#888888", font=("Segoe UI", 8))

        active = self.active_category.get()
        path_colors = {"Sent Path": "#4CAF50", "Natural Path": "#03A9F4"}

        # Paths
        for path_name, pts in self.paths.items():
            is_active = path_name == active
            if len(pts) > 1:
                line_coords = [c for pt in pts for c in self.world_to_canvas(*pt)]
                self.canvas.create_line(
                    *line_coords,
                    fill=path_colors[path_name] if is_active else "#444444",
                    width=4 if is_active else 2,
                    dash=None if is_active else (4, 4),
                )

            for i, pt in enumerate(pts):
                cx, cz = self.world_to_canvas(*pt)
                r = 7 if is_active else 5
                if is_active and i == self.selected_point_index:
                    color = "#FFEB3B"
                elif i == 0:
                    color = "#E91E63"
                else:
                    color = path_colors[path_name]

                self.canvas.create_oval(cx - r, cz - r, cx + r, cz + r, fill=color, outline="white", width=1.5)
                if is_active:
                    self.canvas.create_text(cx, cz - 15, text=f"P{i}", fill="white", font=("Segoe UI", 8, "bold"))

        # Water areas
        is_water_active = active == "Water Areas"
        for area in self.water_areas:
            pts = area.get("points", [])
            if len(pts) > 1:
                line_coords = [c for pt in pts for c in self.world_to_canvas(*pt)]
                self.canvas.create_line(
                    *line_coords,
                    fill="#00BCD4" if is_water_active else "#264d59",
                    width=4 if is_water_active else 2,
                )
            for i, pt in enumerate(pts):
                cx, cz = self.world_to_canvas(*pt)
                r = 7 if is_water_active else 5
                color = "#FFEB3B" if (is_water_active and i == self.selected_point_index) else "#00BCD4"
                self.canvas.create_rectangle(cx - r, cz - r, cx + r, cz + r, fill=color, outline="white")

        # Obstacle areas (read-only)
        for area in self.obstacle_areas:
            pts = area.get("points", [])
            if len(pts) > 1:
                line_coords = [c for pt in pts for c in self.world_to_canvas(*pt)]
                self.canvas.create_line(*line_coords, fill="#555555", width=2, dash=(2, 2))
            for pt in pts:
                cx, cz = self.world_to_canvas(*pt)
                self.canvas.create_polygon(
                    cx, cz - 4, cx + 4, cz, cx, cz + 4, cx - 4, cz, fill="#777777", outline="white"
                )

    def _find_point_at(self, points, x, y):
        for i, pt in enumerate(points):
            cx, cz = self.world_to_canvas(*pt)
            if (x - cx) ** 2 + (y - cz) ** 2 <= self.CLICK_RADIUS_SQ:
                return i
        return None

    def on_canvas_click(self, event):
        active = self.active_category.get()
        if active == "Obstacle Areas":
            return

        if active in ("Sent Path", "Natural Path"):
            pts = self.paths[active]
        elif active == "Water Areas":
            if not self.water_areas:
                self.water_areas.append({"obj_ref": None, "points": [], "is_water": True})
            pts = self.water_areas[-1]["points"]
        else:
            return

        hit = self._find_point_at(pts, event.x, event.y)
        if hit is not None:
            self.selected_point_index = hit
        else:
            pts.append(self.canvas_to_world(event.x, event.y))
            self.selected_point_index = len(pts) - 1

        self.redraw()

    def on_canvas_drag(self, event):
        active = self.active_category.get()
        if active == "Obstacle Areas" or self.selected_point_index is None:
            return

        bx = max(0, min(event.x, self.MAP_WIDTH))
        bz = max(0, min(event.y, self.MAP_HEIGHT))
        world_pt = self.canvas_to_world(bx, bz)

        if active in ("Sent Path", "Natural Path"):
            pts = self.paths[active]
        elif active == "Water Areas" and self.water_areas:
            pts = self.water_areas[-1]["points"]
        else:
            return

        if 0 <= self.selected_point_index < len(pts):
            pts[self.selected_point_index] = world_pt
            self.redraw()

    def on_canvas_right_click(self, event):
        active = self.active_category.get()
        if active == "Obstacle Areas":
            return

        if active in ("Sent Path", "Natural Path"):
            pts = self.paths[active]
            hit = self._find_point_at(pts, event.x, event.y)
            if hit is not None:
                del pts[hit]
                self.selected_point_index = None
                self.redraw()
        elif active == "Water Areas":
            for area in self.water_areas:
                hit = self._find_point_at(area["points"], event.x, event.y)
                if hit is not None:
                    del area["points"][hit]
                    self.selected_point_index = None
                    self.redraw()
                    return

    def on_category_switch(self):
        if self.active_category.get() == "Obstacle Areas":
            self.active_category.set("Sent Path")
        self.selected_point_index = None
        self.redraw()

    def start_new_water_area(self):
        self.water_areas.append({"obj_ref": None, "points": []})
        self.active_category.set("Water Areas")
        self.selected_point_index = None
        self.redraw()
        messagebox.showinfo("New Water Area", "New water area created. Click on the canvas to place points.")

    def clear_active_category(self):
        active = self.active_category.get()
        if active == "Obstacle Areas":
            return

        if active in ("Sent Path", "Natural Path"):
            self.paths[active].clear()
        elif active == "Water Areas":
            self.water_areas.clear()

        self.selected_point_index = None
        self.redraw()

    def load_background_png(self):
        file_path = filedialog.askopenfilename(filetypes=[("PNG Files", "*.png"), ("All Files", "*.*")])
        if not file_path:
            return
        try:
            self.bg_pil_image = Image.open(file_path)
            self.redraw()
            messagebox.showinfo("Success", "Background PNG loaded successfully.")
        except Exception as exc:
            messagebox.showerror("Error", f"Failed to load PNG file:\n{exc}")

    @staticmethod
    def _collect_entities(node, tracks, water_areas, obstacle_areas):
        if isinstance(node, list):
            for item in node:
                Battles2MapEditor._collect_entities(item, tracks, water_areas, obstacle_areas)
            return

        if not isinstance(node, dict):
            return

        e_type = node.get("entity_type")
        children = node.get("entity_children", [])

        if e_type == "Track":
            if any(c.get("entity_type") == "TrackPathNode" for c in children):
                tracks.append(node)
        elif e_type == "MapArea":
            m_area = node.get("map_area", {})
            m_type = m_area.get("type", "")
            is_removable = m_area.get("is_removable", False)

            base_x, _, base_z = node.get("entity_translation", [0.0, 0.0, 0.0])
            pts = [
                (base_x + c.get("entity_translation", [0.0, 0.0, 0.0])[0],
                 base_z + c.get("entity_translation", [0.0, 0.0, 0.0])[2])
                for c in children
                if c.get("entity_type") == "MapArea_Node"
            ]

            if m_type == "Water":
                water_areas.append({"obj_ref": node, "points": pts})
            elif m_type == "Blocker" or is_removable or "obstacle" in node.get("entity_name", "").lower():
                obstacle_areas.append({"obj_ref": node, "points": pts})

        for val in node.values():
            Battles2MapEditor._collect_entities(val, tracks, water_areas, obstacle_areas)

    @staticmethod
    def _extract_track_points(track_obj):
        if not track_obj:
            return []

        children = track_obj.get("entity_children", [])
        nodes = {
            c.get("entity_id"): c
            for c in children
            if c.get("entity_type") == "TrackPathNode"
        }
        if not nodes:
            return []

        base_x, _, base_z = track_obj.get("entity_translation", [0.0, 0.0, 0.0])
        start_node = None

        for c in children:
            if c.get("entity_type") != "TrackPathNode":
                continue
            pnode = c.get("path_node", {})
            name = c.get("entity_name", "")
            if pnode.get("node_type") == 0 or "exit" in name or "entrance" in name:
                start_node = c
                break

        current = start_node or next(iter(nodes.values()))
        visited = set()
        pts = []

        while current:
            cid = current.get("entity_id")
            if cid in visited:
                break
            visited.add(cid)

            tr = current.get("entity_translation", [0.0, 0.0, 0.0])
            pts.append((base_x + tr[0], base_z + tr[2]))

            next_id = current.get("path_node", {}).get("next_node")
            current = nodes.get(next_id)

        return pts

    def load_from_json(self):
        file_path = filedialog.askopenfilename(filetypes=[("JSON Files", "*.json"), ("All Files", "*.*")])
        if not file_path:
            return

        try:
            with open(file_path, "r", encoding="utf-8") as f:
                data = json.load(f)

            self.original_json_data = data
            self.loaded_file_path = file_path

            found_tracks = []
            self.water_areas = []
            self.obstacle_areas = []
            self._collect_entities(data, found_tracks, self.water_areas, self.obstacle_areas)

            self.track_references["Sent Path"] = found_tracks[0] if len(found_tracks) > 0 else None
            self.track_references["Natural Path"] = found_tracks[1] if len(found_tracks) > 1 else None

            self.paths["Sent Path"] = self._extract_track_points(self.track_references["Sent Path"])
            self.paths["Natural Path"] = self._extract_track_points(self.track_references["Natural Path"])

            self.redraw()
            messagebox.showinfo(
                "Success",
                f"Loaded successfully:\n"
                f"- Sent Path: {len(self.paths['Sent Path'])} pts\n"
                f"- Natural Path: {len(self.paths['Natural Path'])} pts\n"
                f"- Water Areas: {len(self.water_areas)} areas\n"
                f"- Obstacles: {len(self.obstacle_areas)} areas",
            )
        except Exception as exc:
            messagebox.showerror("Error", f"Failed to load file:\n{exc}")

    @staticmethod
    def _build_water_nodes(pts, base_x, base_z, base_id):
        return [
            {
                "entity_id": base_id + i,
                "entity_name": "map node",
                "entity_type": "MapArea_Node",
                "entity_translation": [pt[0] - base_x, 0.0, pt[1] - base_z],
            }
            for i, pt in enumerate(pts)
        ]

    def _patch_json_tree(self, node, state, parent_list=None):
        if isinstance(node, list):
            for item in node:
                if isinstance(item, (dict, list)):
                    self._patch_json_tree(item, state, parent_list=node)
            return

        if not isinstance(node, dict):
            return

        area_group = node.get("map_area_group")
        if isinstance(area_group, dict) and "cost_to_remove" in area_group:
            area_group["cost_to_remove"] = 0.0

        if node.get("entity_type") == "MapArea":
            if parent_list is not None and state["parent_container"] is None:
                state["parent_container"] = parent_list

            if node.get("map_area", {}).get("type") == "Water":
                if state["template_water"] is None:
                    state["template_water"] = node

                idx = state["water_index"]
                if idx < len(state["water_areas"]):
                    pts = state["water_areas"][idx]
                    state["water_index"] += 1

                    other_children = [
                        c for c in node.get("entity_children", [])
                        if c.get("entity_type") != "MapArea_Node"
                    ]
                    base_x, _, base_z = node.get("entity_translation", [0.0, 0.0, 0.0])
                    new_nodes = self._build_water_nodes(pts, base_x, base_z, 9000)
                    node["entity_children"] = new_nodes + other_children

        for val in list(node.values()):
            if isinstance(val, list):
                self._patch_json_tree(val, state, parent_list=val)
            elif isinstance(val, dict):
                self._patch_json_tree(val, state, parent_list=None)

    def build_updated_json_bytes(self):
        updated_data = copy.deepcopy(self.original_json_data)
        water_areas_to_save = [area["points"] for area in self.water_areas if area["points"]]

        state = {
            "water_areas": water_areas_to_save,
            "water_index": 0,
            "template_water": None,
            "parent_container": None,
        }
        self._patch_json_tree(updated_data, state)

        # Append newly created water areas
        while state["water_index"] < len(water_areas_to_save):
            pts = water_areas_to_save[state["water_index"]]
            state["water_index"] += 1
            idx = state["water_index"]

            template = state["template_water"]
            container = state["parent_container"]
            if template is None or container is None:
                break

            new_water = copy.deepcopy(template)
            new_water["entity_id"] = 15000 + idx
            new_water["entity_name"] = f"small_pool extra {idx}"
            if pts:
                new_water["entity_translation"] = [pts[0][0], 0.0, pts[0][1]]

            base_x, _, base_z = new_water.get("entity_translation", [0.0, 0.0, 0.0])
            other_children = [
                c for c in new_water.get("entity_children", [])
                if c.get("entity_type") != "MapArea_Node"
            ]
            new_nodes = self._build_water_nodes(pts, base_x, base_z, 9000 + idx * 100)
            new_water["entity_children"] = new_nodes + other_children
            container.append(new_water)

        # Update tracks
        found_tracks = []
        self._collect_entities(updated_data, found_tracks, [], [])

        track_map = {
            "Sent Path": (found_tracks[0] if len(found_tracks) > 0 else None, 590),
            "Natural Path": (found_tracks[1] if len(found_tracks) > 1 else None, 2000),
        }

        for path_name, (track_obj, base_id) in track_map.items():
            if track_obj is None:
                continue

            pts = self.paths[path_name]
            other_children = [
                c for c in track_obj.get("entity_children", [])
                if c.get("entity_type") != "TrackPathNode"
            ]
            base_x, _, base_z = track_obj.get("entity_translation", [0.0, 0.0, 0.0])

            new_nodes = []
            for i, pt in enumerate(pts):
                if i == 0:
                    node_type = 0
                    node_name = "exit_R2" if path_name == "Sent Path" else "entrance"
                elif i == len(pts) - 1:
                    node_type = 1
                    node_name = "exit_R1"
                else:
                    node_type = 2
                    node_name = f"waypoint_R1_{i + 1}"

                node_data = {
                    "entity_id": base_id + i,
                    "entity_name": node_name,
                    "entity_type": "TrackPathNode",
                    "entity_translation": [pt[0] - base_x, 0.0, pt[1] - base_z],
                    "path_node": {"node_type": node_type},
                }
                if i < len(pts) - 1:
                    node_data["path_node"]["next_node"] = base_id + i + 1

                new_nodes.append(node_data)

            track_obj["entity_children"] = new_nodes + other_children

        return updated_data, json.dumps(updated_data, indent=2).encode("utf-8")

    def save_to_json(self, force_dialog=False):
        if self.original_json_data is None:
            messagebox.showwarning("Warning", "Please load an original JSON file first.")
            return

        file_path = self.loaded_file_path
        if force_dialog or not file_path:
            file_path = filedialog.asksaveasfilename(
                defaultextension=".json",
                filetypes=[("JSON Files", "*.json"), ("All Files", "*.*")],
            )
            if not file_path:
                return

        try:
            updated_data, json_bytes = self.build_updated_json_bytes()
            with open(file_path, "wb") as f:
                f.write(json_bytes)

            self.original_json_data = updated_data
            messagebox.showinfo("Success", f"File saved successfully (cost_to_remove = 0.0):\n{file_path}")
        except Exception as exc:
            messagebox.showerror("Error", f"Failed to save file:\n{exc}")

    def _set_controls_enabled(self, enabled):
        state = "normal" if enabled else "disabled"
        for btn in self.action_buttons:
            btn.config(state=state)

    def run_jet_packer(self):
        if self.original_json_data is not None:
            _, json_bytes = self.build_updated_json_bytes()
        else:
            fallback_json = os.path.join(os.getcwd(), "thin_ice.scene.json")
            if not os.path.isfile(fallback_json):
                messagebox.showwarning(
                    "Missing JSON",
                    "Load a JSON file in the editor or place 'thin_ice.scene.json' in the working directory.",
                )
                return
            with open(fallback_json, "rb") as f:
                json_bytes = f.read()

        pil_copy = self.bg_pil_image.copy() if self.bg_pil_image is not None else None
        work_dir = os.getcwd()

        self._set_controls_enabled(False)
        self.status_label.config(text="Packing .JET archive, please wait...")

        def worker():
            try:
                out_path = build_jet_package(json_bytes, pil_image=pil_copy, work_dir=work_dir)
                self.root.after(0, self._on_jet_finished, out_path, None)
            except Exception as exc:
                self.root.after(0, self._on_jet_finished, None, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _on_jet_finished(self, out_path, error_msg):
        self._set_controls_enabled(True)
        self.status_label.config(text="Blockers Info: Free removal enabled (cost_to_remove = 0.0 on save)")

        if error_msg:
            messagebox.showerror("JET Pack Error", error_msg)
        else:
            messagebox.showinfo("Success", f"Successfully created .JET package:\n{out_path}")


if __name__ == "__main__":
    root = tk.Tk()
    Battles2MapEditor(root)
    root.mainloop()