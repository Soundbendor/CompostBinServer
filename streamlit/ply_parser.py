from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np

MAX_MEDIA_BYTES = 25 * 1024 * 1024  # 25 MB safety bound matching api_driver.py
_MAX_HEADER_BYTES = 65_536

_PLY_SCALAR_DTYPES: dict[str, str] = {
    "char": "<i1",
    "int8": "<i1",
    "uchar": "<u1",
    "uint8": "<u1",
    "short": "<i2",
    "int16": "<i2",
    "ushort": "<u2",
    "uint16": "<u2",
    "int": "<i4",
    "int32": "<i4",
    "uint": "<u4",
    "uint32": "<u4",
    "float": "<f4",
    "float32": "<f4",
    "double": "<f8",
    "float64": "<f8",
}

_RGB_CHANNEL_SETS: tuple[tuple[str, str, str], ...] = (
    ("red", "green", "blue"),
    ("diffuse_red", "diffuse_green", "diffuse_blue"),
)


class PLYParseError(ValueError):
    """Raised when a .ply point cloud payload is malformed, unsupported, or oversized."""


@dataclass
class PointCloudData:
    x: np.ndarray
    y: np.ndarray
    z: np.ndarray
    rgb: Optional[np.ndarray]
    total_vertices: int
    valid_vertices: int
    displayed_vertices: int


def _find_header_end(data: bytes) -> tuple[bytes, int]:
    """Locate the end_header line and return (header_bytes, body_offset)."""
    search_window = data[:_MAX_HEADER_BYTES]
    idx = 0
    while idx < len(search_window):
        nl = search_window.find(b"\n", idx)
        if nl == -1:
            line = search_window[idx:]
            next_idx = len(search_window)
        else:
            line = search_window[idx:nl]
            next_idx = nl + 1

        if line.rstrip(b"\r").strip() == b"end_header":
            return search_window[:idx], next_idx
        idx = next_idx

    raise PLYParseError("Missing 'end_header' marker in PLY file.")


def _parse_header(
    header_bytes: bytes,
) -> tuple[str, list[tuple[str, int, list[tuple[str, str]]]]]:
    """Parse PLY header into (format_name, elements) where elements is [(name, count, [(prop, dtype), ...])]."""
    try:
        header_text = header_bytes.decode("ascii")
    except UnicodeDecodeError as exc:
        raise PLYParseError("PLY header is not valid ASCII.") from exc

    lines = [
        line.strip()
        for line in header_text.splitlines()
        if line.strip()
    ]
    if not lines or lines[0] != "ply":
        raise PLYParseError("Missing 'ply' magic header.")

    fmt: Optional[str] = None
    elements: list[tuple[str, int, list[tuple[str, str]]]] = []
    current_name: Optional[str] = None
    current_count: int = 0
    current_props: list[tuple[str, str]] = []
    seen_vertex = False

    for line in lines[1:]:
        parts = line.split()
        keyword = parts[0]

        if keyword in ("comment", "obj_info"):
            continue

        if keyword == "format":
            if len(parts) < 3:
                raise PLYParseError("Malformed PLY format declaration.")
            fmt_name, fmt_version = parts[1], parts[2]
            if fmt_version != "1.0" or fmt_name not in ("binary_little_endian", "ascii"):
                raise PLYParseError(
                    f"Unsupported PLY format '{fmt_name} {fmt_version}'."
                )
            fmt = fmt_name
            continue

        if keyword == "element":
            if len(parts) != 3:
                raise PLYParseError("Malformed PLY element declaration.")
            if current_name is not None:
                elements.append((current_name, current_count, current_props))
            current_name = parts[1]
            try:
                current_count = int(parts[2])
            except ValueError as exc:
                raise PLYParseError("Invalid element count in PLY header.") from exc
            if current_count < 0:
                raise PLYParseError("Negative element count in PLY header.")
            current_props = []
            if current_name == "vertex":
                seen_vertex = True
            continue

        if keyword == "property":
            if current_name is None:
                raise PLYParseError("PLY property declared before any element.")
            if len(parts) >= 2 and parts[1] == "list":
                if current_name == "vertex":
                    raise PLYParseError(
                        "List properties are not supported inside PLY vertex elements."
                    )
                if not seen_vertex:
                    raise PLYParseError(
                        "List properties in elements preceding vertex are not supported."
                    )
                # Trailing elements (e.g., face vertex_indices) are ignored.
                continue

            if len(parts) != 3:
                raise PLYParseError("Malformed PLY scalar property declaration.")
            prop_type, prop_name = parts[1], parts[2]
            if current_name == "vertex" or not seen_vertex:
                dtype_code = _PLY_SCALAR_DTYPES.get(prop_type)
                if dtype_code is None:
                    raise PLYParseError(f"Unsupported PLY property type '{prop_type}'.")
                current_props.append((prop_name, dtype_code))
            continue

        raise PLYParseError(f"Unrecognized PLY header directive '{keyword}'.")

    if current_name is not None:
        elements.append((current_name, current_count, current_props))

    if fmt is None:
        raise PLYParseError("Missing PLY format declaration.")

    return fmt, elements


def _find_rgb_channels(prop_names: set[str]) -> Optional[tuple[str, str, str]]:
    for candidate in _RGB_CHANNEL_SETS:
        if all(channel in prop_names for channel in candidate):
            return candidate
    return None


def _normalize_rgb(r: np.ndarray, g: np.ndarray, b: np.ndarray) -> np.ndarray:
    if r.dtype.kind == "f" or g.dtype.kind == "f" or b.dtype.kind == "f":
        stacked = np.column_stack((r, g, b)).astype(np.float32, copy=False)
        if stacked.size > 0 and float(np.nanmax(stacked)) <= 1.0:
            stacked = stacked * 255.0
        return np.clip(np.rint(stacked), 0, 255).astype(np.uint8)
    return np.clip(np.column_stack((r, g, b)), 0, 255).astype(np.uint8)


def parse_ply_bytes(
    data: bytes,
    max_points: int = 20_000,
    max_bytes: int = MAX_MEDIA_BYTES,
) -> PointCloudData:
    """Parse a binary_little_endian or ASCII PLY point cloud into filtered numpy arrays."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise PLYParseError("PLY payload must be bytes.")
    raw_bytes = bytes(data) if not isinstance(data, bytes) else data
    if len(raw_bytes) == 0:
        raise PLYParseError("Empty PLY payload.")
    if len(raw_bytes) > max_bytes:
        raise PLYParseError("PLY payload exceeds maximum allowed size.")
    if max_points <= 0:
        raise PLYParseError("max_points must be a positive integer.")

    header_bytes, body_offset = _find_header_end(raw_bytes)
    fmt, elements = _parse_header(header_bytes)

    vertex_index: Optional[int] = None
    for idx, (elem_name, _, _) in enumerate(elements):
        if elem_name == "vertex":
            vertex_index = idx
            break

    if vertex_index is None:
        raise PLYParseError("PLY file does not contain a 'vertex' element.")

    _, vertex_count, vertex_props = elements[vertex_index]
    prop_names = {name for name, _ in vertex_props}
    if not {"x", "y", "z"}.issubset(prop_names):
        raise PLYParseError("PLY vertex element must define x, y, and z properties.")

    rgb_channels = _find_rgb_channels(prop_names)

    if vertex_count == 0:
        empty = np.empty(0, dtype=np.float32)
        empty_rgb = np.empty((0, 3), dtype=np.uint8) if rgb_channels else None
        return PointCloudData(
            x=empty,
            y=empty.copy(),
            z=empty.copy(),
            rgb=empty_rgb,
            total_vertices=0,
            valid_vertices=0,
            displayed_vertices=0,
        )

    body = memoryview(raw_bytes)[body_offset:]

    if fmt == "binary_little_endian":
        skip_bytes = 0
        for _, prev_count, prev_props in elements[:vertex_index]:
            if prev_count > 0 and prev_props:
                prev_dtype = np.dtype(
                    [(f"_p{i}_{n}", dt) for i, (n, dt) in enumerate(prev_props)]
                )
                skip_bytes += prev_count * prev_dtype.itemsize

        # Guard against duplicate non-coordinate property names in malformed headers
        seen_names: set[str] = set()
        dtype_fields: list[tuple[str, str]] = []
        for idx, (name, dt) in enumerate(vertex_props):
            field_name = name if name not in seen_names else f"__dup_{idx}_{name}"
            seen_names.add(field_name)
            dtype_fields.append((field_name, dt))

        vertex_dtype = np.dtype(dtype_fields)
        required_bytes = skip_bytes + vertex_count * vertex_dtype.itemsize
        if len(body) < required_bytes:
            raise PLYParseError("Truncated binary PLY vertex payload.")

        vertices = np.frombuffer(
            body,
            dtype=vertex_dtype,
            count=vertex_count,
            offset=skip_bytes,
        )
        x = vertices["x"].astype(np.float32, copy=False)
        y = vertices["y"].astype(np.float32, copy=False)
        z = vertices["z"].astype(np.float32, copy=False)
        if rgb_channels is not None:
            r_col, g_col, b_col = rgb_channels
            rgb: Optional[np.ndarray] = _normalize_rgb(
                vertices[r_col], vertices[g_col], vertices[b_col]
            )
        else:
            rgb = None
    else:
        try:
            body_text = bytes(body).decode("ascii")
        except UnicodeDecodeError as exc:
            raise PLYParseError("ASCII PLY payload is not valid ASCII.") from exc

        skip_lines = sum(prev_count for _, prev_count, _ in elements[:vertex_index])
        data_lines = [line for line in body_text.splitlines() if line.strip()]
        if len(data_lines) < skip_lines + vertex_count:
            raise PLYParseError("Truncated ASCII PLY vertex payload.")

        vertex_lines = data_lines[skip_lines : skip_lines + vertex_count]
        prop_index = {name: i for i, (name, _) in enumerate(vertex_props)}
        prop_dtype = {name: dt for name, dt in vertex_props}
        min_tokens = len(vertex_props)

        ix, iy, iz = prop_index["x"], prop_index["y"], prop_index["z"]
        x_vals = np.empty(vertex_count, dtype=np.float32)
        y_vals = np.empty(vertex_count, dtype=np.float32)
        z_vals = np.empty(vertex_count, dtype=np.float32)

        if rgb_channels is not None:
            ir, ig, ib = (
                prop_index[rgb_channels[0]],
                prop_index[rgb_channels[1]],
                prop_index[rgb_channels[2]],
            )
            rgb_is_float = any(
                prop_dtype[ch] in ("<f4", "<f8") for ch in rgb_channels
            )
            r_vals = np.empty(
                vertex_count, dtype=np.float32 if rgb_is_float else np.int64
            )
            g_vals = np.empty(
                vertex_count, dtype=np.float32 if rgb_is_float else np.int64
            )
            b_vals = np.empty(
                vertex_count, dtype=np.float32 if rgb_is_float else np.int64
            )
        else:
            ir = ig = ib = -1
            rgb_is_float = False
            r_vals = g_vals = b_vals = None

        try:
            for row_idx, line in enumerate(vertex_lines):
                tokens = line.split()
                if len(tokens) < min_tokens:
                    raise PLYParseError(
                        f"ASCII PLY vertex row {row_idx} has fewer columns than header."
                    )
                x_vals[row_idx] = float(tokens[ix])
                y_vals[row_idx] = float(tokens[iy])
                z_vals[row_idx] = float(tokens[iz])
                if rgb_channels is not None and r_vals is not None and g_vals is not None and b_vals is not None:
                    if rgb_is_float:
                        r_vals[row_idx] = float(tokens[ir])
                        g_vals[row_idx] = float(tokens[ig])
                        b_vals[row_idx] = float(tokens[ib])
                    else:
                        r_vals[row_idx] = int(float(tokens[ir]))
                        g_vals[row_idx] = int(float(tokens[ig]))
                        b_vals[row_idx] = int(float(tokens[ib]))
        except ValueError as exc:
            raise PLYParseError("Malformed numeric value in ASCII PLY vertex row.") from exc

        x, y, z = x_vals, y_vals, z_vals
        if rgb_channels is not None and r_vals is not None and g_vals is not None and b_vals is not None:
            rgb = _normalize_rgb(r_vals, g_vals, b_vals)
        else:
            rgb = None

    valid_mask = (
        np.isfinite(x)
        & np.isfinite(y)
        & np.isfinite(z)
        & (z != 0.0)
        & ~((x == 0.0) & (y == 0.0) & (z == 0.0))
    )
    x = x[valid_mask]
    y = y[valid_mask]
    z = z[valid_mask]
    if rgb is not None:
        rgb = rgb[valid_mask]

    valid_vertices = int(x.shape[0])

    if valid_vertices > max_points:
        stride = (valid_vertices + max_points - 1) // max_points
        x = x[::stride]
        y = y[::stride]
        z = z[::stride]
        if rgb is not None:
            rgb = rgb[::stride]

    # Detach from underlying buffer so cached PointCloudData does not pin raw PLY bytes.
    x = np.array(x, dtype=np.float32, copy=True)
    y = np.array(y, dtype=np.float32, copy=True)
    z = np.array(z, dtype=np.float32, copy=True)
    if rgb is not None:
        rgb = np.array(rgb, dtype=np.uint8, copy=True)

    return PointCloudData(
        x=x,
        y=y,
        z=z,
        rgb=rgb,
        total_vertices=vertex_count,
        valid_vertices=valid_vertices,
        displayed_vertices=int(x.shape[0]),
    )
