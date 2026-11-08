function [Fd_cg, Fd_hook, Fp_top, Fp_cg, Tp, ten] = skyscan_environment(t, pd, vd, qd, pp, vp, qp, wp, L, released)
%SKYSCAN_ENVIRONMENT  Forces from the world, all in the WORLD frame (continuous time):
%   Fd_cg   on the drone CG: drag in wind + ground contact of the landing gear
%   Fd_hook on the drone hook: rope reaction
%   Fp_top  on the payload's top (rope attachment): rope tension
%   Fp_cg   on the payload CG: ground contact + friction + drag;   Tp torque damping on the payload
%   ten     rope tension (N). The rope only pulls (slack = 0) and is cut when released.
P = skyscan_params();
pd = pd(:); vd = vd(:); pp = pp(:); vp = vp(:); wp = wp(:);
Rd = quat2R(qd);  Rp = quat2R(qp);

% ---- wind + drag on the drone ----
wind = P.wind(:) + P.gust_amp(:) .* sin(P.gust_w(:) * t);
Fd_cg = -P.c_drag * (vd - wind);
% landing gear on the ground (penalty)
pen = P.gear_h - pd(3);
if pen > 0
    Fn = max(P.gnd_k * 8 * pen - P.gnd_c * 4 * vd(3), 0);
    Fd_cg = Fd_cg + [-P.gnd_mu_c * 4 * vd(1); -P.gnd_mu_c * 4 * vd(2); Fn];
end

% ---- rope ----
hook = pd + Rd * [0; 0; P.hook_z];
top  = pp + Rp * [0; 0; P.pay_dim(3) / 2];
d = hook - top;  dist = norm(d);
ten = 0;
if released < 0.5 && dist > L && dist > 1e-6
    u = d / dist;
    rate = dot(vd - vp, u);
    ten = max(P.rope_k * (dist - L) + P.rope_c * rate, 0);
end
if released < 0.5 && dist > 1e-6
    Fp_top = ten * d / dist;
else
    Fp_top = zeros(3, 1);
end
Fd_hook = -Fp_top;

% ---- payload: ground contact, friction, air drag ----
Fp_cg = -0.05 * (vp - wind);
penp = P.pay_dim(3) / 2 - pp(3);
if penp > 0
    Fn = max(P.gnd_k * penp - P.gnd_c * vp(3), 0);
    Fp_cg = Fp_cg + [-P.gnd_mu_c * vp(1); -P.gnd_mu_c * vp(2); Fn];
    Tp = -0.02 * wp;
else
    Tp = -0.0005 * wp;
end
end

function R = quat2R(q)
q = q(:) / norm(q);
w = q(1); x = q(2); y = q(3); z = q(4);
R = [1 - 2*(y*y + z*z), 2*(x*y - w*z),     2*(x*z + w*y);
     2*(x*y + w*z),     1 - 2*(x*x + z*z), 2*(y*z - w*x);
     2*(x*z - w*y),     2*(y*z + w*x),     1 - 2*(x*x + y*y)];
end
