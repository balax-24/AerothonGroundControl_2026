function [pe, ve, bias] = skyscan_navsensor(p, v)
%SKYSCAN_NAVSENSOR  GPS/EKF position estimate: true position + a slowly wandering horizontal bias
%   (first-order Gauss-Markov, sigma P.gps_sigma, time constant P.gps_tau) + small noise.
%   Runs at P.Ts_ctrl. Code-generation compatible.
persistent P b k
if isempty(P)
    P = skyscan_params();
    b = [0.12; -0.08; 0];  k = 0;
end
k = k + 1;
dt = P.Ts_ctrl;
% deterministic pseudo-random walk (no rng state needed in generated code)
u = [sin(0.0137 * k + 1.3) + sin(0.0071 * k); cos(0.0113 * k + 0.4) + sin(0.0059 * k + 2); 0];
b = b + dt / P.gps_tau * (-b + P.gps_sigma * 1.2 * u);
bias = b;
pe = p(:) + b + [0; 0; 0.02 * sin(0.9 * k * dt)];       % baro wanders ~2 cm
ve = v(:);
end
