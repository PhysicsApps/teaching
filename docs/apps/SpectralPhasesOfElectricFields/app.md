---
authors:
  - ptuemmler
categories:
  - Physics
tags:
  - Electrodynamics
  - Fourier Transform
date: 
    created: 2026-12-09
hide:
  - toc
draft: true
---
# Spectral Phases of Electric Fields
An electric-field pulse can be understood as a superposition of monochromatic
plane waves. 
<!-- more -->
In this app, the spectral amplitude is a Gaussian centered at
\(\omega_0\),

\[
A(\omega)=\exp\!\left[-\frac{1}{2}
\left(\frac{\omega-\omega_0}{\sigma}\right)^2\right],
\]

and each frequency is assigned the spectral phase

\[
\varphi(\omega) = \varphi_0 + (\omega - \omega_0)\varphi_1 + \frac{1}{2}(\omega - \omega_0)^2\varphi_2.
\]

The upper panel shows the resulting field in position space.
It is calculated from the positive-frequency spectrum as

\[
E(x) = \int_0^{12} A(\omega)
\cos\!\bigl(\omega x+\varphi(\omega)\bigr)\,d\omega,
\]

in arbitrary units.
The lower panel displays the individual plane-wave components as oscillations around their angular frequencies.
The panel at the right shows the spectral amplitude \(A(\omega)\) and the spectral phase \(\varphi(\omega)\).

{{embed_app("100%", "1100px")}}
