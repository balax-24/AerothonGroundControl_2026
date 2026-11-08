function [sp, aux] = skyscan_mission(t, pe, ve, pt, qt, pp, ten)
%SKYSCAN_MISSION  The SkyScan Mission 2 state machine (same steps as skyscan/mission.py), with
%   simulated sensors: down/forward camera (QR codes, green banner, red zone) and the TFmini-S
%   servo scanner (ray-cast against the corridor walls and obstacles). Called at P.Ts_mission.
%   pe, ve : estimated position/velocity (GPS, with bias)   pt, qt : true pose (for the sensors)
%   pp     : payload position   ten : rope tension (N)
%   sp  = [x y z yaw vx vy vz armed]
%   aux = [phase rope_length released done banner_err last_similarity red_violations tension]
persistent S P
if t <= 0 || isempty(S)
    P = skyscan_params();
    S = init_state(P);
end
pe = pe(:); ve = ve(:); pt = pt(:); pp = pp(:);
S.t = t;
yaw_t = quat_yaw(qt);
dtm = P.Ts_mission;

% ---------- red zone: count violations, escape (organisers allow 10 s, we leave at once) ----------
inred = pt(1) > P.red(1) && pt(1) < P.red(3) && pt(2) > P.red(2) && pt(2) < P.red(4);
if inred && ~S.in_red, S.red_viol = S.red_viol + 1; logm(sprintf('RED ZONE entered (%d)', S.red_viol)); end
S.in_red = inred;

% ---------- camera: what is in view (down camera) ----------
cam = camera_down(P, S, pe, pt, yaw_t, ve);
for k = 1:numel(cam.red)                       % red zone seen -> no-go area (estimated position)
    if ~S.red_known
        S.red_known = true;  S.nogo = cam.red{k} + P.red_margin * [-1 -1 1 1];
        logm(sprintf('red zone seen -> no-go [%.1f %.1f %.1f %.1f]', S.nogo));
    end
end

ph = S.phase;
switch ph
    case 1  % WAIT (pre-arm on the pad)
        hold_here(pe, 0);  S.armed = 0;
        if t > 2, S.armed = 1; S.home = pe(1:2)'; goto(2, 'TAKEOFF to 5 m'); end

    case 2  % TAKEOFF
        setp([S.home 0] + [0 0 P.takeoff_alt], 0);
        if abs(pe(3) - P.takeoff_alt) < 0.25, goto(3, 'take-off done - to start QR'); end

    case 3  % START_QR: 1 m forward, hover, store the pattern
        q = [S.home + P.start_qr, P.takeoff_alt];
        setp(q, 0);
        if dist2(pe, q) < 0.25 && norm(ve) < 0.3
            S.timer = S.timer + dtm;
            if S.timer > P.hover_decode
                code = cam_code_near(cam, P.start_qr, true);
                if code > 0
                    S.target = code;  S.visited(end + 1, :) = P.start_qr;
                    logm(sprintf('target stored (pattern of start code, = Q%d)', code));
                    goto(4, 'approach forward corridor');
                end
            end
        end

    case 4  % APPROACH_FWD: stand off before the entry (surveyed points), gimbal -25 deg
        e = S.fwd_entry;  stand = [e(1) - P.approach_back, e(2), P.takeoff_alt];
        setp(stand, 0);
        if dist2(pe, stand) < 0.3 && norm(ve) < 0.4, goto(5, 'look for the green banner'); end

    case 5  % ALIGN_FWD on the green ground banner + arch
        [ok, off] = banner_offset(P, pt, yaw_t, 1);
        S.banner_err = off;
        y_sp = pe(2) + off;
        setp([S.fwd_entry(1) - P.approach_back, y_sp, P.takeoff_alt], 0);
        if ok && abs(off) < 0.08, S.timer = S.timer + dtm; else, S.timer = 0; end
        if S.timer > 1.0
            S.lat_fix = y_sp - S.fwd_entry(2);      % GPS/survey error seen by the banner
            logm(sprintf('aligned on banner (lateral fix %.2f m)', S.lat_fix));
            goto(6, 'descend to corridor height');
        end

    case 6  % DESCEND_FWD to 2 m in front of the opening
        y = S.fwd_entry(2) + S.lat_fix;
        q = [S.fwd_entry(1) - 0.8, y, P.corridor_alt];
        setp(q, 0);
        if dist2(pe, q) < 0.15 && abs(pe(3) - P.corridor_alt) < 0.15
            S.s_sp = pe(1);  S.y_sp = pe(2);  S.c_line = S.fwd_entry(2) + S.lat_fix;  goto(7, 'corridor: start (forward)');
        end

    case 7  % CORRIDOR_FWD (+x)
        if corridor_step(+1, S.fwd_exit(1) + 0.8), goto(8, 'corridor: exit - climb to search height'); end

    case 8  % CLIMB_SEARCH
        setp([pe(1:2)' P.search_alt], 0);
        if abs(pe(3) - P.search_alt) < 0.3
            S.lanes = lawnmower(P, P.search_alt);  S.lane_i = 1;
            logm(sprintf('search: %d waypoints, spacing %.1f m', size(S.lanes, 1), evalin('base', 'skyscan_spacing')));
            goto(9, 'search');
        end

    case 9  % SEARCH (lawnmower at 10 m, re-planned around the red zone)
        if inred, S.ret_phase = 9; goto(23, 'escape red zone'); end
        wp = S.lanes(min(S.lane_i, size(S.lanes, 1)), :);
        tgt = route(P, S, pe(1:2)', wp);
        setp([tgt P.search_alt], 0);
        hit = new_code(P, S, cam);
        if any(hit)
            S.cand = hit;  S.timer = 0;  S.insp = 1;
            logm(sprintf('code seen at (%.1f, %.1f) - inspect', hit));
            goto(10, 'inspect');
        elseif norm(pe(1:2)' - wp) < 0.8
            S.lane_i = S.lane_i + 1;
            if S.lane_i > size(S.lanes, 1)
                logm('search pass finished, no match - repeat at confirm height');
                S.lanes = lawnmower(P, P.confirm_alt);  S.lane_i = 1;  S.visited = S.visited(1, :);
            end
        end

    case 10  % INSPECT: over the code at search height, then down to 6 m for the pattern
        alt = P.search_alt;  if S.insp >= 2, alt = P.confirm_alt; end
        q = [S.cand alt];
        setp(q, 0);
        c = cam_code_near(cam, S.cand, false);
        if c < 0, S.cand = cam.qr_est(-c, :); end           % refine the estimate while visible
        if dist2(pe, q) < 0.3 && norm(ve) < 0.35
            S.timer = S.timer + dtm;
            if S.timer > P.hover_decode
                if S.insp == 1
                    S.insp = 2;  S.timer = 0;            % pattern needs a closer look (~7 px/module)
                else
                    code = cam_code_near(cam, S.cand, true);
                    sim = similarity(code, S.target);
                    S.last_sim = sim;
                    S.visited(end + 1, :) = S.cand;
                    if sim >= P.min_sim
                        logm(sprintf('MATCH - target code found (pattern %.2f)', sim));
                        S.drop = S.cand;  S.timer = 0;  goto(11, 'centre over the code');
                    else
                        logm(sprintf('code no match (pattern %.2f)', sim));
                        S.timer = 0;  goto(9, 'resume search');
                    end
                end
            end
        end

    case 11  % DELIVER_CENTER: centre on the code, go down to 5 m
        c = cam_code_near(cam, S.drop, false);
        if c < 0, S.drop = 0.7 * S.drop + 0.3 * cam.qr_est(-c, :); end
        q = [S.drop P.drop_alt];
        setp(q, 0);
        if dist2(pe, q) < P.center_tol && abs(pe(3) - P.drop_alt) < 0.15 && norm(ve) < 0.2
            S.timer = S.timer + dtm;
        else
            S.timer = 0;
        end
        if S.timer > 1.0, logm(sprintf('over target at %.1f m - lowering', pe(3))); goto(12, 'lower payload'); end

    case 12  % LOWER on the winch; the hook releases when the payload rests on the ground (slack)
        setp([S.drop P.drop_alt], 0);
        S.L = S.L + P.winch_down * dtm;
        on_ground = pp(3) < P.pay_dim(3) / 2 + 0.01;
        if on_ground && ten < 0.3 * P.m_pay * P.g, S.slack = S.slack + dtm; else, S.slack = 0; end
        if S.slack > 0.5
            S.released = 1;  S.drop_err = norm(pp(1:2)' - P.qrs(P.target_id, :));
            logm(sprintf('payload on the ground - released, %.2f m from the code centre', S.drop_err));
            goto(13, 'reel the hook in');
        end
        if S.L > P.drop_alt + 1.5, logm('rope fully out but no ground - check'); end

    case 13  % RAISE
        setp([S.drop P.drop_alt], 0);
        S.L = max(S.L - P.winch_up * dtm, P.L0);
        if S.L <= P.L0 + 1e-3, goto(14, 'climb, return lap'); end

    case 14  % CLIMB_RETURN
        setp([pe(1:2)' P.search_alt], 0);
        if abs(pe(3) - P.search_alt) < 0.3, goto(15, 'to the return corridor'); end

    case 15  % APPROACH_RET (delivery side), facing back (-x)
        e = S.ret_entry;  stand = [e(1) + P.approach_back, e(2), P.takeoff_alt];
        tgt = route(P, S, pe(1:2)', stand(1:2));
        setp([tgt max(P.takeoff_alt, min(pe(3), P.search_alt))], pi);
        if dist2(pe, stand) < 0.3 && norm(ve) < 0.4, S.timer = 0; goto(16, 'look for the green banner'); end

    case 16  % ALIGN_RET
        [ok, off] = banner_offset(P, pt, yaw_t, -1);
        S.banner_err = off;
        y_sp = pe(2) - off;                            % facing -x: camera left = -y
        setp([S.ret_entry(1) + P.approach_back, y_sp, P.takeoff_alt], pi);
        if ok && abs(off) < 0.08, S.timer = S.timer + dtm; else, S.timer = 0; end
        if S.timer > 1.0
            S.lat_fix = y_sp - S.ret_entry(2);
            logm(sprintf('aligned on banner (lateral fix %.2f m)', S.lat_fix));
            goto(17, 'descend to corridor height');
        end

    case 17  % DESCEND_RET
        q = [S.ret_entry(1) + 0.8, S.ret_entry(2) + S.lat_fix, P.corridor_alt];
        setp(q, pi);
        if dist2(pe, q) < 0.15 && abs(pe(3) - P.corridor_alt) < 0.15
            S.s_sp = pe(1);  S.y_sp = pe(2);  S.c_line = S.ret_entry(2) + S.lat_fix;  goto(18, 'corridor: start (return, obstacles)');
        end

    case 18  % CORRIDOR_RET (-x)
        if corridor_step(-1, S.ret_exit(1) - 0.8), goto(19, 'corridor: exit - climb'); end

    case 19  % CLIMB_HOME
        setp([pe(1:2)' P.home_alt], pi);
        if abs(pe(3) - P.home_alt) < 0.3, goto(20, 'fly home'); end

    case 20  % GO_HOME
        q = [S.home P.home_alt];
        setp(q, pi);
        if dist2(pe, q) < 0.25 && norm(ve) < 0.3, goto(21, 'LAND'); end

    case 21  % LAND
        S.z_land = max(S.z_land - 0.45 * dtm, -0.5);
        if S.z_land > 1e3, S.z_land = pe(3); end
        setp([S.home S.z_land], pi);
        S.sp(7) = -0.45;
        if pt(3) < P.gear_h + 0.03 && abs(ve(3)) < 0.1, S.timer = S.timer + dtm; else, S.timer = 0; end
        if S.timer > 1.0
            S.armed = 0;  S.land_err = norm(pt(1:2)');
            logm(sprintf('landed %.2f m from the take-off point - disarmed', S.land_err));
            goto(22, 'DONE');
        end

    case 22  % DONE
        S.armed = 0;  S.timer = S.timer + dtm;
        if S.timer > 1.5 && ~S.done
            S.done = 1;
            assignin('base', 'skyscan_log', S.log);
            assignin('base', 'skyscan_result', struct('drop_err', S.drop_err, 'land_err', S.land_err, ...
                'red_violations', S.red_viol, 'mission_time', t - 2, 'phase_t', S.phase_t, ...
                'target_id', S.target, 'lat_fix_fwd', S.lat_fix, 'gps_vs_banner', S.banner_err));
        end

    case 23  % RED_ESCAPE: leave the red zone by the nearest edge
        c = [mean(P.red([1 3])) mean(P.red([2 4]))];
        d = pt(1:2)' - c;  if norm(d) < 1e-3, d = [1 0]; end
        setp([pe(1:2)' + 3 * d / norm(d), pe(3)], S.sp(4));
        if ~inred, goto(S.ret_phase, 'out of the red zone'); end
end

% ---------- time limit -> RTL (as the Pi script) ----------
if t - 2 > P.max_mission_s && S.phase < 19 && S.phase > 1
    logm('ABORT: mission time limit - RTL');  goto(19, 'RTL');
end

sp = S.sp(:);  sp(8) = S.armed;
aux = [S.phase; S.L; S.released; S.done; S.banner_err; S.last_sim; S.red_viol; ten];

% ======================== nested helpers ========================
    function goto(n, msg)
        S.phase_t(end + 1, :) = [t n];
        S.phase = n;  S.timer = 0;  S.z_land = 1e9;
        logm(msg);
    end
    function logm(msg)
        S.log{end + 1, 1} = sprintf('%7.1f s  %s', t, msg);
        fprintf('%s\n', S.log{end});
    end
    function setp(q, yaw)
        S.sp(1:3) = q(:);  S.sp(4) = yaw;  S.sp(5:7) = 0;
    end
    function hold_here(p, yaw)
        S.sp(1:3) = p(:);  S.sp(4) = yaw;  S.sp(5:7) = 0;
    end
    function done = corridor_step(dirn, x_end)
        % wall centring + gap finding from the servo scanner, GPS for the along-track position.
        % The banner-corrected centre line is the prior when a wall is not seen, the target is
        % clamped inside the corridor, and sideways moves are rate limited.
        y_now = pe(2);
        c_rel = dirn * (S.c_line - y_now);                       % centre line, left of travel
        [u_t, ahead, uL, uR, seen] = skyscan_scanner(P, pt, yaw_t, c_rel);
        if all(seen)                                             % both walls: track GPS drift of the line
            S.c_line = 0.97 * S.c_line + 0.03 * (y_now + dirn * (uL + uR) / 2);
        end
        S.scan_last = [uL uR ahead];
        y_t = y_now + dirn * u_t;
        lim = P.W / 2 - P.half_w - 0.02;
        y_t = min(max(y_t, S.c_line - lim), S.c_line + lim);    % the obstacle gaps are 0.3 m off-centre
        step = 0.35 * dtm;                                       % <= 0.35 m/s sideways
        S.y_sp = S.y_sp + min(max(y_t - S.y_sp, -step), step);
        v = P.corr_speed;
        if ahead < 1.2, v = 0.3; end
        if ahead < 1.0 && abs(u_t) > 0.08, v = 0.10; end         % sidestep before going on
        S.s_sp = S.s_sp + dirn * v * dtm;
        if dirn > 0, S.s_sp = min(S.s_sp, pe(1) + 0.5); else, S.s_sp = max(S.s_sp, pe(1) - 0.5); end
        yaw = 0;  if dirn < 0, yaw = pi; end
        S.sp(1:3) = [S.s_sp; S.y_sp; P.corridor_alt];  S.sp(4) = yaw;  S.sp(5:7) = [dirn * v; 0; 0];
        done = (dirn > 0 && pe(1) > x_end) || (dirn < 0 && pe(1) < x_end);
    end
end

% ======================== sensors and planning ========================
function S = init_state(P)
S.phase = 1;  S.t = 0;  S.timer = 0;  S.armed = 0;  S.sp = zeros(8, 1);  S.done = 0;
S.home = [0 0];  S.L = P.L0;  S.released = 0;  S.slack = 0;  S.target = 0;
S.visited = zeros(0, 2);  S.cand = [0 0];  S.insp = 0;  S.drop = [0 0];  S.lanes = zeros(0, 2);
S.lane_i = 1;  S.spacing = 0;  S.red_known = false;  S.nogo = [0 0 0 0];  S.in_red = false;
S.red_viol = 0;  S.banner_err = 0;  S.last_sim = 0;  S.lat_fix = 0;  S.s_sp = 0;  S.y_sp = 0;
S.z_land = 1e9;  S.ret_phase = 9;  S.drop_err = NaN;  S.land_err = NaN;  S.min_clear = inf;
S.scan_last = [0 0 0];  S.c_line = 0;  S.log = {};  S.phase_t = [0 1];
% corridor points "recorded with the drone" (GPS error included)
S.fwd_entry = [P.X0, P.yF] + P.survey_err;  S.fwd_exit = [P.X0 + P.Lc, P.yF] + P.survey_err;
S.ret_entry = [P.X0 + P.Lc, P.yR] + P.survey_err;  S.ret_exit = [P.X0, P.yR] + P.survey_err;
rng(P.seed);
end

function d = dist2(pe, q)
d = norm(pe(1:2)' - q(1:2));
end

function y = quat_yaw(q)
q = q(:) / norm(q);
y = atan2(2 * (q(1) * q(4) + q(2) * q(3)), 1 - 2 * (q(3) ^ 2 + q(4) ^ 2));
end

function cam = camera_down(P, S, pe, pt, yaw, ve)
% Down camera footprint: codes and the red zone in view. Positions are reported from the
% ESTIMATED pose (that is all the Pi knows), so GPS error shows up in them.
alt = max(pt(3), 0.3);
hx = alt * tan(P.hfov / 2);  hz = alt * tan(P.vfov / 2);
off = (pe(1:2) - pt(1:2))';
cam.ids = [];  cam.qr_est = zeros(0, 2);  cam.readable = [];  cam.red = {};
hovering = norm(ve(1:2)) < 0.4;
allq = [P.qrs; P.start_qr];  ids = [1:size(P.qrs, 1), P.target_id];
for i = 1:size(allq, 1)
    [f, l] = to_body(allq(i, :) - pt(1:2)', yaw);
    if abs(f) < hz && abs(l) < hx
        cam.ids(end + 1) = ids(i);
        cam.qr_est(end + 1, :) = allq(i, :) + off + 0.01 * alt * randn(1, 2);
        cam.readable(end + 1) = hovering && alt <= 6.5 && abs(f) < 0.7 * hz && abs(l) < 0.7 * hx;
    end
end
r = P.red;  corners = [r(1) r(2); r(3) r(2); r(3) r(4); r(1) r(4)];
seen = false;
for i = 1:4
    [f, l] = to_body(corners(i, :) - pt(1:2)', yaw);
    if abs(f) < hz && abs(l) < hx, seen = true; end
end
if seen && ~S.red_known, cam.red{1} = r + [off off]; end
end

function [f, l] = to_body(d, yaw)
f = d(1) * cos(yaw) + d(2) * sin(yaw);
l = -d(1) * sin(yaw) + d(2) * cos(yaw);
end

function c = cam_code_near(cam, pos, need_pattern)
% returns the code id (pattern read) or -index (seen, pattern not readable), 0 if not in view
c = 0;
for i = 1:numel(cam.ids)
    if norm(cam.qr_est(i, :) - pos) < 1.5
        if need_pattern && cam.readable(i), c = cam.ids(i); return; end
        c = -i;
        if ~need_pattern, return; end
    end
end
if need_pattern && c < 0, c = 0; end
end

function hit = new_code(P, S, cam)
hit = [0 0];
for i = 1:numel(cam.ids)
    q = cam.qr_est(i, :);
    if q(1) < P.zone(1) - 1 || q(1) > P.zone(3) + 1 || q(2) < P.zone(2) - 1 || q(2) > P.zone(4) + 1, continue; end
    if ~isempty(S.visited) && min(vecnorm(S.visited - q, 2, 2)) < 1.5, continue; end
    hit = q;  return;
end
end

function s = similarity(code, target)
% pattern similarity from the bench test of skyscan/vision.py at 5-7 m:
% same code 0.83-0.98, different codes 0.45-0.74
if code <= 0, s = 0; return; end
if code == target, s = 0.83 + 0.15 * rand; else, s = 0.45 + 0.29 * rand; end
end

function L = lawnmower(P, alt)
z = P.zone;  inset = 2;
spacing = 2 * alt * tan(P.hfov / 2) * 0.7 * (1 - 0.2);
ys = (z(2) + inset):spacing:(z(4) - inset);
if ys(end) < z(4) - inset - 0.5, ys(end + 1) = z(4) - inset; end
L = zeros(0, 2);  flip = false;
for y = ys
    xs = [z(1) + inset, z(3) - inset];  if flip, xs = fliplr(xs); end
    L = [L; xs(1) y; xs(2) y]; %#ok<AGROW>
    flip = ~flip;
end
assignin('base', 'skyscan_spacing', spacing);
end

function tgt = route(P, S, cur, wp)
% go straight, or via a corner of the (inflated) red zone if the straight line crosses it
tgt = wp;
if ~S.red_known || ~seg_hits_box(cur, wp, S.nogo), return; end
b = S.nogo + 0.5 * [-1 -1 1 1];
cs = [b(1) b(2); b(3) b(2); b(3) b(4); b(1) b(4)];
best = inf;
for i = 1:4
    if seg_hits_box(cur, cs(i, :), S.nogo), continue; end
    d = norm(cs(i, :) - cur) + norm(wp - cs(i, :));
    if d < best, best = d; tgt = cs(i, :); end
end
if norm(tgt - cur) < 0.6, tgt = wp; end
end

function hit = seg_hits_box(a, b, box)
hit = false;
for s = linspace(0, 1, 60)
    p = a + s * (b - a);
    if p(1) > box(1) && p(1) < box(3) && p(2) > box(2) && p(2) < box(4), hit = true; return; end
end
end

function [ok, off] = banner_offset(P, pt, yaw, side)
% Green banner (ground strip + arch) in view of the gimbal at -25 deg: lateral offset (m) of its
% centre, left of the camera axis positive. side = +1 forward entry, -1 return entry.
if side > 0, c = [P.X0 - 0.65, P.yF]; else, c = [P.X0 + P.Lc + 0.65, P.yR]; end
[f, l] = to_body(c - pt(1:2)', yaw);
ok = f > 1 && f < 12 && abs(atan2(l, f)) < P.hfov / 2;
off = 0;  if ok, off = l + 0.02 * randn; end
end
