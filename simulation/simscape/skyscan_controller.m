function [Fb, Tb, info] = skyscan_controller(sp, pe, ve, q, w_world, released)
%SKYSCAN_CONTROLLER  GUIDED-style cascade (position -> velocity -> attitude -> rate), quad-X mixer,
%   motor lag and battery. Runs at P.Ts_ctrl. Code-generation compatible.
%   sp   = [x y z yaw vx vy vz armed] setpoint from the mission
%   pe, ve = estimated (GPS) position / velocity, world frame
%   q    = drone orientation quaternion [w x y z] (body -> world), w_world = angular velocity (world)
%   Fb, Tb = thrust force and torque on the drone, body frame
%   info = [T1 T2 T3 T4 V_pack I_pack SOC tilt_deg]
persistent P vint Tm soc A Ainv
if isempty(P)
    P = skyscan_params();
    vint = zeros(3, 1);  Tm = zeros(4, 1);  soc = 1.0;
    A = [ones(1, 4); P.motors(:, 2)'; -P.motors(:, 1)'; P.k_q * P.motors(:, 3)'];
    Ainv = inv(A);
end
dt = P.Ts_ctrl;
R = quat2R(q);
w = R' * w_world(:);                                   % body rates
armed = sp(8) > 0.5;
m = P.m_drone + P.m_pay * (released < 0.5);

% ---- position -> velocity ----
e_p = sp(1:3) - pe(:);
v_cmd = P.Kp_pos(:) .* e_p + sp(5:7);
vxy = norm(v_cmd(1:2));
if vxy > P.v_max_xy, v_cmd(1:2) = v_cmd(1:2) * P.v_max_xy / vxy; end
v_cmd(3) = min(max(v_cmd(3), -P.v_dn), P.v_up);

% ---- velocity -> acceleration (PI) ----
e_v = v_cmd - ve(:);
if armed, vint = vint + e_v * dt; else, vint = zeros(3, 1); end
vint = min(max(vint, -2), 2);
a_cmd = P.Kp_vel(:) .* e_v + P.Ki_vel(:) .* vint;
% drag feed-forward
a_cmd = a_cmd + P.c_drag / m * ve(:);
f = m * (a_cmd + [0; 0; P.g]);
f(3) = max(f(3), 0.2 * m * P.g);
% limit tilt
fxy = norm(f(1:2));  fmax = f(3) * tan(P.tilt_max);
if fxy > fmax, f(1:2) = f(1:2) * fmax / fxy; end

% ---- desired attitude ----
zb = f / norm(f);
yaw = sp(4);
xc = [cos(yaw); sin(yaw); 0];
yb = cross(zb, xc);  yb = yb / norm(yb);
xb = cross(yb, zb);
Rd = [xb yb zb];
thrust = dot(f, R(:, 3));

% ---- attitude -> rate -> torque ----
E = 0.5 * (Rd' * R - R' * Rd);
e_R = [E(3, 2); E(1, 3); E(2, 1)];
w_cmd = -P.Kp_att(:) .* e_R;
w_cmd = min(max(w_cmd, -3), 3);
alpha = P.Kp_rate(:) .* (w_cmd - w);                  % rad/s^2
tau = P.J * alpha + cross(w, P.J * w);

% ---- mixer + saturation + motor lag ----
Tcmd = Ainv * [thrust; tau];
Tcmd = min(max(Tcmd, 0), P.T_max);
if ~armed, Tcmd = zeros(4, 1); end
Tm = Tm + dt / P.tau_m * (Tcmd - Tm);
wr = A * Tm;
Fb = [0; 0; wr(1)];
Tb = wr(2:4);

% ---- battery (momentum theory + drive efficiency) ----
Adisk = pi * P.prop_r ^ 2;
Pmech = sum(Tm .^ 1.5) / sqrt(2 * P.rho * Adisk) / P.FoM;
Pel = Pmech / P.eta_drive + P.P_avionics;
ocv = P.bat_cells * (3.5 + 0.7 * soc);                 % 4S: 14.0 V empty .. 16.8 V full
I = Pel / max(ocv - 0.5, 1);
V = ocv - I * P.bat_R;
soc = max(soc - I * dt / 3600 / P.bat_Ah, 0);
tilt = acosd(min(max(R(3, 3), -1), 1));
info = [Tm; V; I; soc; tilt];
end

function R = quat2R(q)
q = q(:) / norm(q);
w = q(1); x = q(2); y = q(3); z = q(4);
R = [1 - 2*(y*y + z*z), 2*(x*y - w*z),     2*(x*z + w*y);
     2*(x*y + w*z),     1 - 2*(x*x + z*z), 2*(y*z - w*x);
     2*(x*z - w*y),     2*(y*z + w*x),     1 - 2*(x*x + y*y)];
end
