function skyscan_build_model()
%SKYSCAN_BUILD_MODEL  Builds SkyScanMission.slx: Simscape Multibody quad + payload on a winch rope,
%   the Mission 2 practice field, and the SkyScan controller / mission logic.
%   Team Ignite Knights 4.0 - SAE AeroTHON 2026.
P = skyscan_params();
mdl = 'SkyScanMission';
if bdIsLoaded(mdl), close_system(mdl, 0); end
if exist([mdl '.slx'], 'file'), delete([mdl '.slx']); end
new_system(mdl);  load_system('sm_lib');  load_system('nesl_utility');
B = Builder(mdl);

%% ---------------- world ----------------
world = B.add('sm_lib/Frames and Transforms/World Frame', 'World', [20 20]);
mech  = B.add('sm_lib/Utilities/Mechanism Configuration', 'Mechanism', [20 80]);
solv  = B.add('nesl_utility/Solver Configuration', 'Solver', [20 140]);
W = B.cp(world);  W = W(1);
B.pc(W, B.cp1(mech));  B.pc(W, B.cp1(solv));

%% ---------------- field (visual, fixed to the world) ----------------
col.ground = [0.42 0.55 0.32];  col.wall = [0.82 0.82 0.85];  col.obst = [0.95 0.55 0.2];
col.green = [0 0.61 0.28];  col.red = [0.93 0.11 0.14];  col.black = [0.05 0.05 0.05];  col.white = [1 1 1];
B.fixedBox(W, 'Ground', [16 0 -0.01], [64 34 0.02], col.ground, 1);
x0 = P.X0;  xm = P.X0 + P.Lc / 2;
for k = 1:3
    y = [P.W 0 -P.W];
    B.fixedBox(W, sprintf('Wall%d', k), [xm y(k) P.wall_h / 2], [P.Lc P.wall_t P.wall_h], col.wall, 0.55);
end
for k = 1:size(P.obst, 1)
    o = P.obst(k, :);
    B.fixedBox(W, sprintf('Obstacle%d', k), [o(1) mean(o(2:3)) P.wall_h / 2], [P.obst_t o(3) - o(2) P.wall_h], col.obst, 0.9);
end
% banners: green at the correct openings (ground + arch), red at the wrong ones
B.fixedBox(W, 'GreenBannerStart', [x0 - 0.65 P.yF 0.003], [0.61 P.W - 0.15 0.006], col.green, 1);
B.fixedBox(W, 'GreenArchStart',   [x0 - 0.03 P.yF P.wall_h - 0.15], [0.02 P.W - 0.1 0.30], col.green, 1);
B.fixedBox(W, 'RedPanelStart',    [x0 - 0.65 P.yR 0.003], [0.61 P.W - 0.15 0.006], col.red, 1);
B.fixedBox(W, 'GreenBannerDeliv', [x0 + P.Lc + 0.65 P.yR 0.003], [0.61 P.W - 0.15 0.006], col.green, 1);
B.fixedBox(W, 'GreenArchDeliv',   [x0 + P.Lc + 0.03 P.yR P.wall_h - 0.15], [0.02 P.W - 0.1 0.30], col.green, 1);
B.fixedBox(W, 'RedPanelDeliv',    [x0 + P.Lc + 0.65 P.yF 0.003], [0.61 P.W - 0.15 0.006], col.red, 1);
% QR codes (1 m black code on a 4 ft white sheet), start code, red zone, take-off pad, zone cones
qr = [P.qrs; P.start_qr];
for k = 1:size(qr, 1)
    B.fixedBox(W, sprintf('QRsheet%d', k), [qr(k, :) 0.002], [1.22 1.22 0.004], col.white, 1);
    B.fixedBox(W, sprintf('QRcode%d', k),  [qr(k, :) 0.005], [1.0 1.0 0.004], col.black, 1);
end
r = P.red;
B.fixedBox(W, 'RedZoneBorder', [mean(r([1 3])) mean(r([2 4])) 0.002], [r(3) - r(1) + 0.3, r(4) - r(2) + 0.3, 0.004], col.white, 1);
B.fixedBox(W, 'RedZone', [mean(r([1 3])) mean(r([2 4])) 0.005], [r(3) - r(1), r(4) - r(2), 0.004], col.red, 1);
B.fixedBox(W, 'TakeoffPad', [0 0 0.003], [0.91 0.91 0.006], [0.15 0.15 0.15], 1);
z = P.zone;  cz = [z(1) z(2); z(3) z(2); z(1) z(4); z(3) z(4)];
for k = 1:4
    B.fixedBox(W, sprintf('Cone%d', k), [cz(k, :) 0.2], [0.25 0.25 0.4], col.obst, 1);
end

%% ---------------- drone ----------------
z0 = P.gear_h;
jd = B.add('sm_lib/Joints/6-DOF Joint', 'DroneJoint', [300 400]);
B.set(jd, 'PzPositionTargetSpecify', 'on');  B.set(jd, 'PzPositionTargetValue', num2str(z0));
B.pc(W, B.port(jd, 'L', 1));
D = B.port(jd, 'R', 1);                                   % drone body frame (at the CG)
body = B.solid('Brick', 'Body', D, [0 0 0], 0, [0.18 0.18 0.07], [0.75 0.08 0.1], 1);
B.set(body, 'InertiaType', {'Custom'});
B.set(body, 'Mass', num2str(P.m_drone));
B.set(body, 'CenterOfMass', '[0 0 0]');
B.set(body, 'MomentsOfInertia', mat2str(diag(P.J)'));
B.set(body, 'ProductsOfInertia', '[0 0 0]');
B.solid('Brick', 'ArmA', D, [0 0 0.02], 45, [P.wheelbase 0.025 0.02], [0.1 0.1 0.1], 1, 1e-3);
B.solid('Brick', 'ArmB', D, [0 0 0.02], -45, [P.wheelbase 0.025 0.02], [0.1 0.1 0.1], 1, 1e-3);
for k = 1:4
    m = P.motors(k, :);
    B.solid('Cyl', sprintf('Motor%d', k), D, [m(1) m(2) 0.045], 0, [0.018 0.035], [0.15 0.15 0.15], 1, 1e-3);
    pc = [0.85 0.85 0.85];  if k == 1 || k == 3, pc = [0.9 0.2 0.2]; end     % red = front props
    B.solid('Cyl', sprintf('Prop%d', k), D, [m(1) m(2) 0.07], 0, [P.prop_r 0.004], pc, 0.3, 1e-3);
end
for k = 1:4
    sx = 1 - 2 * (k > 2);  sy = 1 - 2 * mod(k, 2);
    B.solid('Brick', sprintf('Leg%d', k), D, [0.09 * sx 0.11 * sy -P.gear_h / 2], 0, [0.015 0.015 P.gear_h], [0.1 0.1 0.1], 1, 1e-3);
end
B.solid('Brick', 'SkidL', D, [0 0.11 -P.gear_h + 0.01], 0, [0.3 0.02 0.02], [0.1 0.1 0.1], 1, 1e-3);
B.solid('Brick', 'SkidR', D, [0 -0.11 -P.gear_h + 0.01], 0, [0.3 0.02 0.02], [0.1 0.1 0.1], 1, 1e-3);
B.solid('Sph', 'Camera', D, [0.11 0 -0.06], 0, 0.03, [0.2 0.2 0.25], 1, 1e-3);
hookF = B.frame('Hook', D, [0 0 P.hook_z], 0);

%% ---------------- payload ----------------
jp = B.add('sm_lib/Joints/6-DOF Joint', 'PayloadJoint', [300 900]);
zp = z0 + P.hook_z - P.L0 - P.pay_dim(3) / 2;
B.set(jp, 'PzPositionTargetSpecify', 'on');  B.set(jp, 'PzPositionTargetValue', num2str(zp));
B.pc(W, B.port(jp, 'L', 1));
PL = B.port(jp, 'R', 1);
pay = B.solid('Brick', 'Payload', PL, [0 0 0], 0, P.pay_dim, [1 0.6 0.1], 1);
B.set(pay, 'InertiaType', {'Calculate from Geometry', 'CalculateFromGeometry'});
B.set(pay, 'BasedOnType', {'Mass'});  B.set(pay, 'Mass', num2str(P.m_pay));
topF = B.frame('PayloadTop', PL, [0 0 P.pay_dim(3) / 2], 0);

%% ---------------- sensing (world -> body) ----------------
sd = B.sensors('D', W, D, [700 300]);
sp_ = B.sensors('P', W, PL, [700 800]);

%% ---------------- forces ----------------
fThrust = B.force('Thrust', D, 'Attached', false, [1500 300]);
fTorque = B.force('Torque', D, 'Attached', true,  [1500 350]);
fDcg    = B.force('DroneEnv', D, 'World', false, [1500 400]);
fHook   = B.force('HookRope', hookF, 'World', false, [1500 450]);
fPtop   = B.force('PayRope', topF, 'World', false, [1500 800]);
fPcg    = B.force('PayGround', PL, 'World', false, [1500 850]);
fPtq    = B.force('PayTorque', PL, 'World', true, [1500 900]);

%% ---------------- signals and algorithms ----------------
clk = B.add('simulink/Sources/Clock', 'Clock', [900 100]);
nav = B.mfun('NavSensor', 'function [pe, ve, bias] = f(p, v)\n[pe, ve, bias] = skyscan_navsensor(p, v);\n', [1000 200]);
ctl = B.mfun('Controller', 'function [Fb, Tb, info] = f(sp, pe, ve, q, w, rel)\n[Fb, Tb, info] = skyscan_controller(sp, pe, ve, q, w, rel);\n', [1250 250]);
env = B.mfun('Environment', ['function [Fd_cg, Fd_hook, Fp_top, Fp_cg, Tp, ten] = f(t, pd, vd, qd, pp, vp, qp, wp, L, rel)\n' ...
    '[Fd_cg, Fd_hook, Fp_top, Fp_cg, Tp, ten] = skyscan_environment(t, pd, vd, qd, pp, vp, qp, wp, L, rel);\n'], [1250 700]);
mis = B.mfun('Mission', ['function [sp, aux] = f(t, pe, ve, pt, qt, pp, ten)\ncoder.extrinsic(''skyscan_mission'');\n' ...
    'sp = zeros(8, 1);  aux = zeros(8, 1);\n[sp, aux] = skyscan_mission(t, pe, ve, pt, qt, pp, ten);\n'], [1100 500]);

% fixed port sizes (Simulink cannot infer them around the physics feedback loop)
Z = struct('Controller', {{'sp', 8, 'pe', 3, 've', 3, 'q', 4, 'w', 3, 'rel', 1, 'Fb', 3, 'Tb', 3, 'info', 8}}, ...
    'NavSensor', {{'p', 3, 'v', 3, 'pe', 3, 've', 3, 'bias', 3}}, ...
    'Environment', {{'t', 1, 'pd', 3, 'vd', 3, 'qd', 4, 'pp', 3, 'vp', 3, 'qp', 4, 'wp', 3, 'L', 1, 'rel', 1, ...
                     'Fd_cg', 3, 'Fd_hook', 3, 'Fp_top', 3, 'Fp_cg', 3, 'Tp', 3, 'ten', 1}}, ...
    'Mission', {{'t', 1, 'pe', 3, 've', 3, 'pt', 3, 'qt', 4, 'pp', 3, 'ten', 1, 'sp', 8, 'aux', 8}});
for f = fieldnames(Z)'
    ch = sfroot().find('-isa', 'Stateflow.EMChart', 'Path', [mdl '/' f{1}]);
    L = Z.(f{1});
    for k = 1:2:numel(L)
        d = ch.find('-isa', 'Stateflow.Data', 'Name', L{k});
        d.Props.Array.Size = sprintf('[%d 1]', L{k + 1});
    end
end

Tc = num2str(P.Ts_ctrl);  Tm = num2str(P.Ts_mission);
% fixed rates: the controller mixes 250 Hz and 20 Hz inputs and would otherwise run every solver step
for f = {'Controller', 'NavSensor', 'Mission'}
    ch = sfroot().find('-isa', 'Stateflow.EMChart', 'Path', [mdl '/' f{1}]);
    ch.ChartUpdate = 'DISCRETE';
    if strcmp(f{1}, 'Mission'), ch.SampleTime = Tm; else, ch.SampleTime = Tc; end
end
% nav sensor (discrete, controller rate)
B.wire(B.zoh(sd.p, Tc), nav, 1);  B.wire(B.zoh(sd.v, Tc), nav, 2);
% mission (20 Hz)
B.wire(B.zoh(B.out(clk, 1), Tm), mis, 1);
B.wire(B.zoh(B.out(nav, 1), Tm), mis, 2);  B.wire(B.zoh(B.out(nav, 2), Tm), mis, 3);
B.wire(B.zoh(sd.p, Tm), mis, 4);  B.wire(B.zoh(sd.q, Tm), mis, 5);  B.wire(B.zoh(sp_.p, Tm), mis, 6);
tenDelay = B.add('simulink/Discrete/Unit Delay', 'TensionDelay', [1000 650]);
set_param(tenDelay, 'SampleTime', Tm);
B.wireh(B.out(tenDelay, 1), mis, 7);
% aux demux
dm = B.add('simulink/Signal Routing/Demux', 'AuxDemux', [1300 520]);  set_param(dm, 'Outputs', '8');
B.lh(B.out(mis, 2), B.in(dm, 1));
% controller (250 Hz)
B.wire(B.out(mis, 1), ctl, 1);
B.wire(B.zoh(B.out(nav, 1), Tc), ctl, 2);  B.wire(B.zoh(B.out(nav, 2), Tc), ctl, 3);
B.wire(B.zoh(sd.q, Tc), ctl, 4);  B.wire(B.zoh(sd.w, Tc), ctl, 5);
B.wire(B.out(dm, 3), ctl, 6);
% environment (continuous)
B.wire(B.out(clk, 1), env, 1);
B.wire(sd.p, env, 2);  B.wire(sd.v, env, 3);  B.wire(sd.q, env, 4);
B.wire(sp_.p, env, 5);  B.wire(sp_.v, env, 6);  B.wire(sp_.q, env, 7);  B.wire(sp_.w, env, 8);
B.wire(B.out(dm, 2), env, 9);  B.wire(B.out(dm, 3), env, 10);
B.lh(B.out(env, 6), B.in(tenDelay, 1));
% forces into the multibody
B.feed(B.out(ctl, 1), fThrust, 'N');  B.feed(B.out(ctl, 2), fTorque, 'N*m');
B.feed(B.out(env, 1), fDcg, 'N');  B.feed(B.out(env, 2), fHook, 'N');
B.feed(B.out(env, 3), fPtop, 'N');  B.feed(B.out(env, 4), fPcg, 'N');  B.feed(B.out(env, 5), fPtq, 'N*m');
% stop when the mission is done
cmp = B.add('simulink/Logic and Bit Operations/Compare To Constant', 'DoneCheck', [1450 560]);
set_param(cmp, 'relop', '>', 'const', '0.5');
stp = B.add('simulink/Sinks/Stop Simulation', 'Stop', [1550 560]);
B.lh(B.out(dm, 4), B.in(cmp, 1));  B.lh(B.out(cmp, 1), B.in(stp, 1));
% logging (20 Hz)
B.log(sd.p, 'log_p');  B.log(B.out(nav, 1), 'log_pe');  B.log(B.out(nav, 3), 'log_bias');
B.log(B.out(mis, 1), 'log_sp');  B.log(B.out(mis, 2), 'log_aux');  B.log(B.out(ctl, 3), 'log_info');
B.log(sp_.p, 'log_pp');  B.log(sd.v, 'log_v');
for k = 5:8, term = B.add('simulink/Sinks/Terminator', sprintf('Term%d', k), [1450 600 + 30 * k]); B.lh(B.out(dm, k), B.in(term, 1)); end
term = B.add('simulink/Sinks/Terminator', 'Term1', [1450 590]);  B.lh(B.out(dm, 1), B.in(term, 1));

%% ---------------- solver ----------------
set_param(mdl, 'Solver', 'ode23t', 'MaxStep', '0.01', 'RelTol', '1e-3', 'StopTime', '1100', ...
    'ReturnWorkspaceOutputs', 'on', 'SignalLogging', 'off', 'SaveOutput', 'off', 'SaveTime', 'off');
try, set_param(mdl, 'SimscapeLogType', 'none'); catch, end
try, Simulink.BlockDiagram.arrangeSystem(mdl); catch, end
save_system(mdl);
fprintf('built %s.slx: %d blocks; %d parameter warnings\n', mdl, numel(find_system(mdl, 'Type', 'Block')), numel(B.warns));
for k = 1:numel(B.warns), fprintf('  warn: %s\n', B.warns{k}); end
assignin('base', 'skyscan_build_warnings', B.warns);
end
