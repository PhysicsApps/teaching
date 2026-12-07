from __future__ import annotations

from typing import Iterable

import numpy as np
import plotly.graph_objects as go
from shiny import reactive
from shiny.express import input, render, ui
from shinywidgets import render_widget


RADIUS = 1.0
VALID_EPSILON = 1e-10
FLAT_PROJECTION_EPSILON = 1e-8


def _surface_trace(
    x: np.ndarray,
    y: np.ndarray,
    z: np.ndarray,
    color: str,
    name: str,
    opacity: float,
) -> go.Surface:
    """Create a single-colour Plotly surface without a colour bar."""

    return go.Surface(
        x=x,
        y=y,
        z=z,
        surfacecolor=np.zeros_like(x),
        colorscale=[[0, color], [1, color]],
        showscale=False,
        opacity=opacity,
        name=name,
        hoverinfo="skip",
        showlegend=False,
    )


def _mapped_coordinates(kx: np.ndarray, ky: np.ndarray) -> dict[str, np.ndarray]:
    """Map k-space coordinates to the spherical and flat detectors.

    A point ``(kx, ky)`` on the virtual detector at ``z = RADIUS`` maps to
    the back hemisphere of a radius-one sphere and, by central projection, to
    the flat detector at ``z = -RADIUS``.  This is the mapping used in the
    reference notebook.
    """

    radial_squared = kx**2 + ky**2
    sphere_z = -np.sqrt(np.clip(RADIUS**2 - radial_squared, 0, None))

    # r*tan(theta) in the notebook can diverge at the edge of the k-space
    # disk. Keep it finite so the projected pixels remain representable.
    denominator = np.sqrt(np.maximum(RADIUS**2 - radial_squared, FLAT_PROJECTION_EPSILON**2))
    flat_x = RADIUS * kx / denominator
    flat_y = RADIUS * ky / denominator

    return {
        "kspace": np.stack((kx, ky, np.full_like(kx, RADIUS)), axis=-1),
        "sphere": np.stack((kx, ky, sphere_z), axis=-1),
        "flat": np.stack((flat_x, flat_y, np.full_like(kx, -RADIUS)), axis=-1),
    }


def _real_space_coordinates(flat_x: np.ndarray, flat_y: np.ndarray) -> dict[str, np.ndarray]:
    """Map an equidistant flat-detector grid back to k-space and the sphere."""

    radial_squared = flat_x**2 + flat_y**2
    denominator = np.sqrt(RADIUS**2 + radial_squared)
    kx = RADIUS * flat_x / denominator
    ky = RADIUS * flat_y / denominator
    sphere_z = -(RADIUS**2) / denominator

    return {
        "kspace": np.stack((kx, ky, np.full_like(kx, RADIUS)), axis=-1),
        "sphere": np.stack((kx, ky, sphere_z), axis=-1),
        "flat": np.stack((flat_x, flat_y, np.full_like(flat_x, -RADIUS)), axis=-1),
    }


def _cell_corners(points: np.ndarray) -> np.ndarray:
    """Return the four corners of a 2x2 cell in perimeter order."""

    return np.array(
        [points[0, 0], points[0, 1], points[1, 1], points[1, 0]],
        dtype=float,
    )


def _build_geometry(
    grid_size: int,
    flat_limit: float | None,
    highlight_kx: float,
    highlight_ky: float,
    grid_space: str,
) -> dict[str, object]:
    """Build all valid detector cells and select the nearest highlighted cell."""

    grid_axis = np.linspace(-RADIUS, RADIUS, grid_size + 1)
    if grid_space == "real":
        flat_axis = np.linspace(-flat_limit, flat_limit, grid_size + 1)
        flat_x_grid, flat_y_grid = np.meshgrid(flat_axis, flat_axis)
        coordinate_grids = _real_space_coordinates(flat_x_grid, flat_y_grid)
        valid_vertices = np.ones_like(flat_x_grid, dtype=bool)
    else:
        kx_grid, ky_grid = np.meshgrid(grid_axis, grid_axis)
        coordinate_grids = _mapped_coordinates(kx_grid, ky_grid)
        valid_vertices = kx_grid**2 + ky_grid**2 <= RADIUS**2 + VALID_EPSILON

    cells: list[dict[str, object]] = []
    for row in range(grid_size):
        for column in range(grid_size):
            valid_cell = valid_vertices[row : row + 2, column : column + 2]
            if not np.all(valid_cell):
                continue

            mapped = {
                detector: points[row : row + 2, column : column + 2]
                for detector, points in coordinate_grids.items()
            }
            flat = mapped["flat"].copy()
            if grid_space == "real":
                assert flat_limit is not None
                flat_outside = False
                flat[..., 0] = np.clip(flat[..., 0], -flat_limit, flat_limit)
                flat[..., 1] = np.clip(flat[..., 1], -flat_limit, flat_limit)
            else:
                # A k-space grid has no arbitrary flat-detector boundary.  Keep
                # every projected pixel at its full size.
                flat_outside = False

            kspace_corners = _cell_corners(mapped["kspace"])
            kx_bounds = (float(np.min(kspace_corners[:, 0])), float(np.max(kspace_corners[:, 0])))
            ky_bounds = (float(np.min(kspace_corners[:, 1])), float(np.max(kspace_corners[:, 1])))

            cells.append(
                {
                    "row": row,
                    "column": column,
                    "center": np.array(
                        [
                            np.mean(kspace_corners[:, 0]),
                            np.mean(kspace_corners[:, 1]),
                        ]
                    ),
                    "kx_bounds": kx_bounds,
                    "ky_bounds": ky_bounds,
                    "kspace": mapped["kspace"],
                    "sphere": mapped["sphere"],
                    "flat": flat,
                    "flat_unclipped": mapped["flat"],
                    "flat_clipped": flat_outside,
                }
            )

    if not cells:
        raise ValueError("The detector grid does not contain a valid cell.")

    selected = min(
        cells,
        key=lambda cell: float(np.sum((cell["center"] - np.array([highlight_kx, highlight_ky])) ** 2)),
    )
    return {
        "cells": cells,
        "selected": selected,
        "flat_limit": (
            float(flat_limit)
            if flat_limit is not None
            else max(
                float(np.max(np.abs(cell["flat"][..., :2])))
                for cell in cells
            )
        ),
        "grid_axis": grid_axis,
    }


def _add_mesh(
    figure: go.Figure,
    cells: Iterable[dict[str, object]],
    detector: str,
    color: str,
    name: str,
    opacity: float = 0.84,
) -> None:
    """Add all quadrilateral cells for one detector as one Mesh3d trace."""

    x: list[float] = []
    y: list[float] = []
    z: list[float] = []
    i: list[int] = []
    j: list[int] = []
    k: list[int] = []

    for cell in cells:
        corners = _cell_corners(cell[detector])
        start = len(x)
        x.extend(corners[:, 0].tolist())
        y.extend(corners[:, 1].tolist())
        z.extend(corners[:, 2].tolist())
        i.extend([start, start])
        j.extend([start + 1, start + 2])
        k.extend([start + 2, start + 3])

    if not x:
        return

    figure.add_trace(
        go.Mesh3d(
            x=x,
            y=y,
            z=z,
            i=i,
            j=j,
            k=k,
            color=color,
            opacity=1,
            # flatshading=True,
            name=name,
            hoverinfo="skip",
            showlegend=False,
        )
    )


def _add_cell_edges(
    figure: go.Figure,
    cells: Iterable[dict[str, object]],
    detector: str,
    color: str,
    width: float,
    name: str,
) -> None:
    """Add the pixel boundaries for a detector as one line trace."""

    x: list[float | None] = []
    y: list[float | None] = []
    z: list[float | None] = []

    for cell in cells:
        corners = _cell_corners(cell[detector])
        for start, end in zip(corners, np.roll(corners, -1, axis=0)):
            x.extend([float(start[0]), float(end[0]), None])
            y.extend([float(start[1]), float(end[1]), None])
            z.extend([float(start[2]), float(end[2]), None])

    if not x:
        return

    figure.add_trace(
        go.Scatter3d(
            x=x,
            y=y,
            z=z,
            mode="lines",
            line=dict(color=color, width=width),
            name=name,
            hoverinfo="skip",
            showlegend=False,
        )
    )


def _add_segments(
    figure: go.Figure,
    segments: Iterable[tuple[np.ndarray, np.ndarray]],
    color: str,
    width: float,
    name: str,
    dash: str | None = None,
) -> None:
    """Add many disconnected 3-D line segments in one Plotly trace."""

    x: list[float | None] = []
    y: list[float | None] = []
    z: list[float | None] = []
    for start, end in segments:
        x.extend([float(start[0]), float(end[0]), None])
        y.extend([float(start[1]), float(end[1]), None])
        z.extend([float(start[2]), float(end[2]), None])

    if not x:
        return

    line = dict(color=color, width=width)
    if dash is not None:
        line["dash"] = dash
    figure.add_trace(
        go.Scatter3d(
            x=x,
            y=y,
            z=z,
            mode="lines",
            line=line,
            name=name,
            hoverinfo="skip",
            showlegend=False,
        )
    )


def _add_detector_bases(
    figure: go.Figure,
    view: str,
    flat_limit: float,
    colors: dict[str, str],
) -> None:
    """Add the physical sphere, flat detector, and virtual k-space plane."""

    def visible(detector: str) -> bool:
        return view == "all" or view == detector

    if visible("kspace"):
        plane_axis = np.array([-RADIUS, RADIUS])
        plane_x, plane_y = np.meshgrid(plane_axis, plane_axis)
        plane_z = np.full_like(plane_x, RADIUS)
        figure.add_trace(
            _surface_trace(
                plane_x,
                plane_y,
                plane_z,
                colors["kspace_base"],
                "Virtual k-space detector",
                0.16,
            )
        )

        circle = np.linspace(0, 2 * np.pi, 160)
        figure.add_trace(
            go.Scatter3d(
                x=RADIUS * np.cos(circle),
                y=RADIUS * np.sin(circle),
                z=np.full_like(circle, RADIUS + 0.002),
                mode="lines",
                line=dict(color=colors["kspace_edge"], width=3),
                name="k-space boundary",
                hoverinfo="skip",
                showlegend=False,
            )
        )

    if visible("sphere"):
        theta = np.linspace(np.pi / 2, np.pi, 28)
        phi = np.linspace(0, 2 * np.pi, 56)
        theta_grid, phi_grid = np.meshgrid(theta, phi, indexing="ij")
        sphere_x = RADIUS * np.sin(theta_grid) * np.cos(phi_grid)
        sphere_y = RADIUS * np.sin(theta_grid) * np.sin(phi_grid)
        sphere_z = RADIUS * np.cos(theta_grid)
        figure.add_trace(
            _surface_trace(
                sphere_x,
                sphere_y,
                sphere_z,
                colors["sphere_base"],
                "Spherical detector",
                0.24,
            )
        )

    if visible("flat"):
        flat_axis = np.array([-flat_limit, flat_limit])
        flat_x, flat_y = np.meshgrid(flat_axis, flat_axis)
        flat_z = np.full_like(flat_x, -RADIUS)
        figure.add_trace(
            _surface_trace(
                flat_x,
                flat_y,
                flat_z,
                colors["flat_base"],
                "Flat detector",
                0.18,
            )
        )
        _add_segments(
            figure,
            [
                (
                    np.array([flat_x[0, 0], flat_y[0, 0], -RADIUS]),
                    np.array([flat_x[0, 1], flat_y[0, 1], -RADIUS]),
                ),
                (
                    np.array([flat_x[0, 1], flat_y[0, 1], -RADIUS]),
                    np.array([flat_x[1, 1], flat_y[1, 1], -RADIUS]),
                ),
                (
                    np.array([flat_x[1, 1], flat_y[1, 1], -RADIUS]),
                    np.array([flat_x[1, 0], flat_y[1, 0], -RADIUS]),
                ),
                (
                    np.array([flat_x[1, 0], flat_y[1, 0], -RADIUS]),
                    np.array([flat_x[0, 0], flat_y[0, 0], -RADIUS]),
                ),
            ],
            colors["flat_edge"],
            2,
            "Flat detector boundary",
        )


def _add_detector_labels(
    figure: go.Figure,
    view: str,
    flat_limit: float,
    colors: dict[str, str],
) -> None:
    """Place readable colour-coded labels next to the three detectors."""

    labels = {
        "kspace": ("Virtual k-space detector", (0, 0, RADIUS + 0.16), colors["kspace_edge"]),
        "sphere": ("Spherical detector", (RADIUS, RADIUS, 0), colors["sphere_edge"]),
        "flat": (
            "Flat detector",
            (0.62 * flat_limit, 0.62 * flat_limit, -RADIUS - 0.05),
            colors["flat_edge"],
        ),
    }
    detectors = ("kspace", "sphere", "flat") if view == "all" else (view,)
    for detector in detectors:
        label, position, color = labels[detector]
        figure.add_trace(
            go.Scatter3d(
                x=[position[0]],
                y=[position[1]],
                z=[position[2]],
                mode="text",
                text=[label],
                textfont=dict(color=color, size=13),
                hoverinfo="skip",
                showlegend=False,
            )
        )


def _arrow(figure: go.Figure, start: np.ndarray, end: np.ndarray, color: str, name: str) -> None:
    """Draw a labelled 3-D arrow."""

    _add_segments(figure, [(start, end)], color, 2, name)
    figure.add_trace(
        go.Cone(
            x=[end[0]], y=[end[1]], z=[end[2]],
            u=[end[0] - start[0]], v=[end[1] - start[1]], w=[end[2] - start[2]],
            anchor="tip", sizemode="absolute", sizeref=0.12,
            colorscale=[[0, color], [1, color]], showscale=False,
            hoverinfo="skip", showlegend=False,
        )
    )


def _axis_label(figure: go.Figure, position: np.ndarray, label: str, color: str) -> None:
    figure.add_trace(
        go.Scatter3d(
            x=[position[0]], y=[position[1]], z=[position[2]], mode="text",
            text=[label], textfont=dict(color=color, size=12),
            hoverinfo="skip", showlegend=False,
        )
    )


def _add_detector_axes(figure: go.Figure, flat_limit: float, color: str) -> None:
    """Add physically meaningful coordinate arrows for all three detectors."""

    # Cartesian coordinates in the two planar detector surfaces.
    for z, half_width, x_label, y_label, prefix in (
        (RADIUS + 0.015, RADIUS, "k_x [1/m]", "k_y [1/m]", "Virtual detector"),
        (-RADIUS - 0.015, flat_limit, "x [m]", "y [m]", "Flat detector"),
    ):
        x_start = np.array([-half_width, 0.0, z])
        x_end = np.array([half_width, 0.0, z])
        y_start = np.array([0.0, -half_width, z])
        y_end = np.array([0.0, half_width, z])
        _arrow(figure, x_start, x_end, color, f"{prefix} x-axis")
        _arrow(figure, y_start, y_end, color, f"{prefix} y-axis")
        _axis_label(figure, x_end + np.array([0.08, 0.0, 0.0]), x_label, color)
        _axis_label(figure, y_end + np.array([0.0, 0.08, 0.0]), y_label, color)

    # On the spherical detector, theta is the polar angle and phi the
    # azimuthal angle. Show them as tangent arrows along the sphere.
    theta = 3 * np.pi / 4
    phi = np.pi / 4
    theta_values = np.linspace(np.pi / 2 + 0.08, theta, 32)
    theta_points = np.column_stack((
        RADIUS * np.sin(theta_values) * np.cos(phi),
        RADIUS * np.sin(theta_values) * np.sin(phi),
        RADIUS * np.cos(theta_values),
    ))
    phi_values = np.linspace(0.08, phi, 32)
    phi_points = np.column_stack((
        RADIUS * np.sin(theta) * np.cos(phi_values),
        RADIUS * np.sin(theta) * np.sin(phi_values),
        np.full_like(phi_values, RADIUS * np.cos(theta)),
    ))
    _add_segments(figure, zip(theta_points[:-1], theta_points[1:]), color, 2, "theta direction")
    _add_segments(figure, zip(phi_points[:-1], phi_points[1:]), color, 2, "phi direction")
    _arrow(figure, theta_points[-2], theta_points[-1], color, "theta arrow")
    _arrow(figure, phi_points[-2], phi_points[-1], color, "phi arrow")
    _axis_label(figure, theta_points[-1] + np.array([0.06, 0.06, -0.02]), "theta", color)
    _axis_label(figure, phi_points[-1] + np.array([0.06, 0.06, 0.02]), "phi", color)

def _add_mapping_rays(
    figure: go.Figure,
    selected: dict[str, object],
    view: str,
    colors: dict[str, str],
) -> None:
    """Draw the selected field's projections between detector geometries."""

    sphere_corners = _cell_corners(selected["sphere"])
    if view == "all":
        kspace_corners = _cell_corners(selected["kspace"])
        flat_corners = _cell_corners(selected["flat"])
        origin = np.zeros(3)
        _add_segments(
            figure,
            list(zip(kspace_corners, sphere_corners)),
            colors["ray_kspace"],
            2,
            "k-space to sphere projection",
        )
        _add_segments(
            figure,
            [(origin, point) for point in sphere_corners],
            colors["ray_sphere"],
            2,
            "Centre to spherical detector",
        )
        _add_segments(
            figure,
            list(zip(sphere_corners, flat_corners)),
            colors["ray_flat"],
            2,
            "Sphere to flat-detector projection",
        )
    elif view == "sphere":
        _add_segments(
            figure,
            [(np.zeros(3), point) for point in sphere_corners],
            colors["ray_sphere"],
            2,
            "Centre to selected spherical field",
        )
    elif view == "flat":
        flat_corners = _cell_corners(selected["flat"])
        _add_segments(
            figure,
            [(np.zeros(3), point) for point in flat_corners],
            colors["ray_flat"],
            2,
            "Centre to selected flat field",
        )


def _make_figure(
    geometry: dict[str, object],
    view: str,
    show_rays: bool,
    dark_mode: bool,
) -> go.Figure:
    """Create the interactive detector diagram."""

    if dark_mode:
        colors = {
            "background": "rgb(28, 30, 32)",
            "axis": "#e9ecef",
            "kspace_base": "#4c83a8",
            "kspace": "#52a9df",
            "kspace_edge": "#9bd8f5",
            "sphere_base": "#a84f55",
            "sphere": "#e87575",
            "sphere_edge": "#ffb0a8",
            "flat_base": "#528c68",
            "flat": "#69c58f",
            "flat_edge": "#a7ebbd",
            "flat_clipped": "#8a9299",
            "ray_kspace": "#86d7ff",
            "ray_sphere": "#ff9b8e",
            "ray_flat": "#98e6ae",
            "highlight": "#ffd166",
        }
        template = "plotly_dark"
    else:
        colors = {
            "background": "white",
            "axis": "#343a40",
            "kspace_base": "#b9def2",
            "kspace": "#87ceeb",
            "kspace_edge": "#287aa5",
            "sphere_base": "#f2b5b5",
            "sphere": "#ef8b82",
            "sphere_edge": "#a63d40",
            "flat_base": "#c2e8cf",
            "flat": "#90dca7",
            "flat_edge": "#257343",
            "flat_clipped": "#d4d8dc",
            "ray_kspace": "#5fb8e5",
            "ray_sphere": "#e87575",
            "ray_flat": "#61bd7b",
            "highlight": "#f2b134",
        }
        template = "plotly_white"

    cells = geometry["cells"]
    selected = geometry["selected"]
    flat_limit = float(geometry["flat_limit"])

    figure = go.Figure()
    # _add_detector_bases(figure, view, flat_limit, colors)
    _add_detector_labels(figure, view, flat_limit, colors)

    visible = {
        "kspace": view in ("all", "kspace"),
        "sphere": view in ("all", "sphere"),
        "flat": view in ("all", "flat"),
    }

    if visible["kspace"]:
        _add_mesh(figure, cells, "kspace", colors["kspace"], "k-space pixels")
        _add_cell_edges(figure, cells, "kspace", colors["kspace_edge"], 1, "k-space pixel boundaries")
    if visible["sphere"]:
        _add_mesh(figure, cells, "sphere", colors["sphere"], "Spherical pixels")
        _add_cell_edges(figure, cells, "sphere", colors["sphere_edge"], 1, "Spherical pixel boundaries")
    if visible["flat"]:
        unclipped = [cell for cell in cells if not cell["flat_clipped"]]
        clipped = [cell for cell in cells if cell["flat_clipped"]]
        _add_mesh(figure, unclipped, "flat", colors["flat"], "Flat pixels")
        _add_mesh(figure, clipped, "flat", colors["flat_clipped"], "Clipped flat pixels")
        _add_cell_edges(figure, unclipped, "flat", colors["flat_edge"], 1, "Flat pixel boundaries")
        _add_cell_edges(figure, clipped, "flat", colors["flat_clipped"], 1, "Clipped flat pixel boundaries")

    for detector in ("kspace", "sphere", "flat"):
        if visible[detector]:
            _add_mesh(figure, [selected], detector, colors["highlight"], f"Selected {detector} field", 0.98)
            _add_cell_edges(figure, [selected], detector, colors["highlight"], 4, f"Selected {detector} boundary")

    if show_rays:
        _add_mapping_rays(figure, selected, view, colors)

    # Detector centre and the incident-beam direction from the notebook.
    figure.add_trace(
        go.Scatter3d(
            x=[0],
            y=[0],
            z=[0],
            mode="markers",
            marker=dict(color="#b22222", size=7, line=dict(color=colors["axis"], width=1)),
            name="Detector centre",
            hovertemplate="Detector centre<extra></extra>",
            showlegend=False,
        )
    )
    _add_segments(
        figure,
        [(np.array([0, 0, -RADIUS]), np.array([0, 0, 1.25 * RADIUS]))],
        "black" if not dark_mode else "white",
        3,
        "Laser direction",
    )

    _add_detector_axes(figure, flat_limit, colors["axis"])

    extent = max(flat_limit, 1.25)
    selected_center = selected["center"]
    figure.update_layout(
        template=template,
        paper_bgcolor=colors["background"],
        plot_bgcolor=colors["background"],
        margin=dict(l=0, r=0, t=42, b=0),
        height=700,
        showlegend=False,
        scene=dict(
            aspectmode="cube",
            xaxis=dict(
                title="x / kx",
                range=[-extent, extent],
                visible=False,
                showspikes=False,
            ),
            yaxis=dict(
                title="y / ky",
                range=[-extent, extent],
                visible=False,
                showspikes=False,
            ),
            zaxis=dict(
                title="z",
                range=[-extent, extent],
                visible=False,
                showspikes=False,
            ),
            camera=dict(eye=dict(x=1.65, y=1.65, z=1.2)),
        ),
        meta=dict(selected_kx=float(selected_center[0]), selected_ky=float(selected_center[1])),
    )
    return figure

with ui.sidebar(title="Detector settings"):
    ui.input_select(
        "grid_space",
        "Equidistant grid in",
        {
            "kspace": "k-space",
            "real": "real space (flat detector)",
        },
        selected="kspace",
    )
    ui.input_slider("grid_size", "Pixels per side", min=4, max=24, value=16, step=1)
    with ui.panel_conditional("input.grid_space == 'real'"):
        ui.input_slider(
            "flat_limit",
            "Flat-detector half-width",
            min=1.1,
            max=4.0,
            value=2.0,
            step=0.1,
        )
    with ui.accordion(id="field_settings", open=True):
        with ui.accordion_panel("Highlight a k-space field"):
            ui.input_slider("highlight_kx", "kx", min=-0.9, max=0.9, value=0.25, step=0.05)
            ui.input_slider("highlight_ky", "ky", min=-0.9, max=0.9, value=0.35, step=0.05)
            ui.tags.small("The nearest valid pixel is selected when the coordinates fall outside the disk.")
    ui.input_switch("show_rays", "Show mapping rays", True)
    ui.input_dark_mode(id="dark_mode")


@reactive.calc
def current_geometry() -> dict[str, object]:
    return _build_geometry(
        grid_size=int(input.grid_size()),
        flat_limit=(float(input.flat_limit()) if input.grid_space() == "real" else None),
        highlight_kx=float(input.highlight_kx()),
        highlight_ky=float(input.highlight_ky()),
        grid_space=input.grid_space(),
    )

with ui.card(full_screen=True):
    @render_widget
    def detector_plot():
        return _make_figure(
            current_geometry(),
            view="all",
            show_rays=input.show_rays(),
            dark_mode=input.dark_mode() == "dark",
        )
