import numpy as np
import plotly.graph_objects as go
from plotly.colors import sample_colorscale
from plotly.subplots import make_subplots
from shiny import App, ui
from shinywidgets import output_widget, render_widget


app_ui = ui.page_sidebar(
    ui.sidebar(
        ui.h4("Wave-packet parameters"),
        ui.input_slider("w0", "Central frequency ω₀", 0.5, 6.0, 2.5, step=0.1),
        ui.input_slider("sigma", "Spectral width σ", 0.05, 1.5, 0.65, step=0.05),
        ui.hr(),
        ui.h4("Spectral phase"),
        ui.input_slider("phi0", "Constant phase φ₀", -3.2, 3.2, 0.0, step=0.05),
        ui.input_slider("phi1", "Linear phase φ₁", -4.0, 4.0, 0.0, step=0.1),
        ui.input_slider("phi2", "Quadratic phase φ₂", -3.0, 3.0, 0.0, step=0.1),
        ui.hr(),
        ui.h4("Visualization"),
        ui.input_checkbox("scale_components", "Scale plane waves by A(ω)", True),
        ui.input_checkbox("color_components", "Color wave components", True),
        ui.input_checkbox("show_phase", "Show spectral phase φ(ω)", False),
        ui.input_slider("n_components", "Number of plane waves", 1, 63, 31, step=2),
        ui.input_slider("wave_amp", "Plane wave amplitude", 0.1, 1, 0.3, step=0.1),
        ui.input_dark_mode(id="dark_mode"),
        open="always",
    ),
    ui.card(
        output_widget("plots", height="960px"),
    ),
)


def server(input, output, session):
    x = np.linspace(-12, 12, 1200)
    omega = np.linspace(0.0, 12.0, 1800)

    def theme():
        return "plotly_dark" if input.dark_mode() == "dark" else "plotly_white"

    def spectrum():
        w0, sigma = input.w0(), input.sigma()
        amplitude = np.exp(-0.5 * ((omega - w0) / sigma) ** 2)
        phase = input.phi0() + (omega - w0) * input.phi1() + 0.5 * (omega - w0) ** 2 * input.phi2()
        return amplitude, phase

    @render_widget
    def plots():
        amplitude, phase = spectrum()
        field = np.trapezoid(amplitude[None, :] * np.cos(omega[None, :] * x[:, None] + phase[None, :]), omega, axis=1)
        field /= np.max(np.abs(field))
        active = np.flatnonzero(amplitude > amplitude.max() * 0.01)
        if input.n_components() == 1:
            indices = np.array([np.argmin(np.abs(omega - input.w0()))])
        else:
            indices = np.linspace(active[0], active[-1], input.n_components(), dtype=int)
            indices = np.unique(np.clip(indices, 0, len(omega) - 1))
        fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.08)
        fig.add_trace(go.Scatter(x=x, y=field, mode="lines", name="E(x)", line=dict(color="#1769aa", width=3)), row=1, col=1)
        alphas = [0.22 + 0.55 * a / amplitude.max() for a in amplitude[indices]]
        if input.color_components():
            colors = [
                color.replace("rgb(", "rgba(").replace(")", f",{alpha:.2f})")
                for color, alpha in zip(sample_colorscale("Plasma", omega[indices] / 12.0), alphas)
            ]
        else:
            colors = [f"rgba(23,105,170,{alpha:.2f})" for alpha in alphas]
        component_amplitudes = amplitude[indices] if input.scale_components() else np.ones_like(amplitude[indices])
        for i, (idx, component_amplitude) in enumerate(zip(indices, component_amplitudes)):
            wave = component_amplitude * np.cos(omega[idx] * x + phase[idx])
            fig.add_trace(go.Scatter(x=x, y=omega[idx] + input.wave_amp() * wave, mode="lines", line=dict(color=colors[i], width=1.5), name=f"ω = {omega[idx]:.2f}", legendgroup="components"), row=2, col=1)

        fig.add_trace(go.Scatter(x=amplitude, y=omega, mode="lines", name="A(ω)", line=dict(color="#1769aa", width=3), xaxis="x3", yaxis="y2"))
        if input.show_phase():
            phase_color = "#cf3985"
            fig.add_trace(go.Scatter(x=phase, y=omega, mode="lines", name="φ(ω)", line=dict(color=phase_color, width=2), xaxis="x4", yaxis="y2"))
            fig.update_layout(
                xaxis4=dict(title="φ(ω) [rad]", overlaying="x3", side="top", anchor="y2",
                            color=phase_color, nticks=4, showgrid=False, zeroline=False),
            )
        fig.update_layout(
            template=theme(),
            height=960,
            showlegend=False,
            xaxis=dict(title="Position x", range=[-10, 10], domain=[0, 0.84]),
            xaxis2=dict(title="Position x", range=[-10, 10], domain=[0, 0.84], matches="x"),
            xaxis3=dict(title="A(ω)", range=[-0.1, 1.1], domain=[0.88, 1], anchor="y2", showgrid=False, zeroline=False),
            yaxis=dict(title="Field amplitude", range=[-1, 1.1]),
            yaxis2=dict(title="Angular frequency ω", range=[0, 12.0], zeroline=True),
            hovermode=False,
            margin=dict(l=55, r=70, t=25, b=50),
        )
        return fig


app = App(app_ui, server)
