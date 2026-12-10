import numpy as np
import plotly.graph_objects as go
from plotly.colors import sample_colorscale
from plotly.subplots import make_subplots
from shiny import App, reactive, ui
from shinywidgets import output_widget, render_widget


MAX_COMPONENTS = 63


app_ui = ui.page_sidebar(
    ui.sidebar(
        ui.h4("Wave-packet parameters"),
        ui.input_slider("w0", "Central frequency ω₀", 0.5, 6.0, 2.5, step=0.1, animate=True),
        ui.input_slider("sigma", "Spectral width σ", 0.05, 1.5, 0.65, step=0.05, animate=True),
        ui.hr(),
        ui.h4("Spectral phase"),
        ui.input_slider("phi0", "Constant phase φ₀", -3.2, 3.2, 0.0, step=0.05, animate=True),
        ui.input_slider("phi1", "Linear phase φ₁", -4.0, 4.0, 0.0, step=0.1, animate=True),
        ui.input_slider("phi2", "Quadratic phase φ₂", -3.0, 3.0, 0.0, step=0.1, animate=True),
        ui.hr(),
        ui.h4("Visualization"),
        ui.input_checkbox("scale_components", "Scale plane waves by A(ω)", True),
        ui.input_checkbox("scale_alpha", "Scale transparency by A(ω)", True),
        ui.input_checkbox("color_components", "Color wave components", True),
        ui.input_checkbox("show_phase", "Show spectral phase φ(ω)", True),
        ui.input_slider("n_components", "Number of plane waves", 1, MAX_COMPONENTS, 31, step=2),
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

    @reactive.calc
    def spectrum():
        w0, sigma = input.w0(), input.sigma()
        offset = omega - w0
        amplitude = np.exp(-0.5 * (offset / sigma) ** 2)
        phase = input.phi0() + offset * input.phi1() + 0.5 * offset ** 2 * input.phi2()
        return amplitude, phase

    @reactive.calc
    def electric_field():
        amplitude, phase = spectrum()
        return np.trapezoid(
            amplitude[None, :] * np.cos(omega[None, :] * x[:, None] + phase[None, :]),
            omega,
            axis=1,
        )

    @render_widget
    def plots():
        fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.08)
        fig.add_trace(
            go.Scatter(x=x.tolist(), mode="lines", name="E(x)", line=dict(color="#1769aa", width=3)),
            row=1,
            col=1,
        )
        fig.add_traces([
            go.Scatter(
                x=x.tolist(), mode="lines", line=dict(width=1.5), legendgroup="components",
                xaxis="x2", yaxis="y2", visible=False,
            )
            for _ in range(MAX_COMPONENTS)
        ])
        fig.add_trace(go.Scatter(
            y=omega.tolist(), mode="lines", name="A(ω)", line=dict(color="#1769aa", width=3),
            xaxis="x3", yaxis="y2",
        ))
        phase_color = "#cf3985"
        fig.add_trace(go.Scatter(
            y=omega.tolist(), mode="lines", name="φ(ω)", line=dict(color=phase_color, width=2),
            xaxis="x4", yaxis="y2", visible=False,
        ))
        fig.update_layout(
            template="plotly_white",
            height=960,
            showlegend=False,
            xaxis=dict(title="Position x", range=[-10, 10], domain=[0, 0.84]),
            xaxis2=dict(title="Position x", range=[-10, 10], domain=[0, 0.84], matches="x"),
            xaxis3=dict(title="A(ω)", range=[-0.1, 1.1], domain=[0.88, 1], anchor="y2", showgrid=False, zeroline=False),
            xaxis4=dict(
                title="φ(ω) [rad]", overlaying="x3", side="top", anchor="y2",
                color=phase_color, nticks=4, showgrid=False, zeroline=False,
                range=[-1, 1], fixedrange=True, visible=False,
            ),
            yaxis=dict(title="Field amplitude (arb. units)", range=[-4, 4]),
            yaxis2=dict(title="Angular frequency ω", range=[0, 12.0], zeroline=True),
            hovermode=False,
            margin=dict(l=55, r=70, t=25, b=50),
        )
        return fig

    @reactive.effect
    def update_plots():
        fig = plots.widget
        if fig is None:
            return

        field_trace, *components, spectrum_trace, phase_trace = fig.data
        amplitude, phase = spectrum()
        peak = amplitude.max()
        count = input.n_components()
        if count == 1:
            indices = np.array([np.argmin(np.abs(omega - input.w0()))])
        else:
            active = np.flatnonzero(amplitude > peak * 0.01)
            indices = np.unique(np.linspace(active[0], active[-1], count, dtype=int))

        frequencies = omega[indices]
        alphas = (
            0.22 + 0.78 * amplitude[indices] / peak
            if input.scale_alpha()
            else np.full_like(frequencies, 1.0, dtype=float)
        )
        if input.color_components():
            colors = [
                color.replace("rgb(", "rgba(").replace(")", f",{alpha:.2f})")
                for color, alpha in zip(
                    sample_colorscale("Plasma", frequencies / 12.0),
                    alphas,
                )
            ]
        else:
            colors = [f"rgba(23,105,170,{alpha:.2f})" for alpha in alphas]

        heights = input.wave_amp() * (
            amplitude[indices] if input.scale_components() else np.ones_like(frequencies)
        )
        waves = frequencies[:, None] + heights[:, None] * np.cos(
            frequencies[:, None] * x + phase[indices, None]
        )
        field = electric_field()
        show_phase = input.show_phase()
        phase_limit = max(1.0, 1.05 * float(np.max(np.abs(phase))))
        template = "plotly_dark" if input.dark_mode() == "dark" else "plotly_white"

        with fig.batch_update():
            field_trace.y = field.tolist()
            spectrum_trace.x = amplitude.tolist()
            phase_trace.x = phase.tolist()
            phase_trace.visible = show_phase
            fig.layout.xaxis4.visible = show_phase
            fig.layout.xaxis4.range = [-phase_limit, phase_limit]
            fig.layout.template = template
            for trace, frequency, wave, color in zip(components, frequencies, waves, colors):
                trace.name = f"ω = {frequency:.2f}"
                trace.y = wave.tolist()
                trace.line.color = color
                trace.visible = True
            for trace in components[len(indices):]:
                trace.visible = False


app = App(app_ui, server)
