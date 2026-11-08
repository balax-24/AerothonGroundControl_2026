function R = skyscan_report(out)
%SKYSCAN_REPORT  Plots and a pass/fail summary of a SkyScan Mission 2 run (results/ folder).
P = skyscan_params();
if ~exist('results', 'dir'), mkdir('results'); end
try, set(groot, 'DefaultFigureTheme', 'light'); catch, end      % readable on MATLAB Online's dark theme
g = @(name) getts(out, name);
[t, p] = g('log_p');
A = @(name) align_ts(out, name, t);              % every signal on the same time base as log_p
pe = A('log_pe');  spv = A('log_sp');  aux = A('log_aux');  info = A('log_info');
pp = A('log_pp');  v = A('log_v');  bias = A('log_bias');
phase = aux(:, 1);
names = phase_names();
res = struct();
try, res = evalin('base', 'skyscan_result'); catch, end
logm = {};  try, logm = evalin('base', 'skyscan_log'); catch, end

%% ---------- metrics ----------
R.mission_time = t(end) - 2;
R.done = any(aux(:, 4) > 0.5);
R.max_tilt = max(info(:, 8));
R.soc_used = 100 * (1 - info(end, 7));
R.min_voltage = min(info(info(:, 1) > 0.5, 5));
R.max_current = max(info(:, 6));
R.red_violations = aux(end, 7);
R.drop_err = NaN;  R.land_err = norm(p(end, 1:2));
if isfield(res, 'drop_err'), R.drop_err = res.drop_err; end
R.payload_final = pp(end, :);
R.payload_on_target = norm(pp(end, 1:2) - P.qrs(P.target_id, :));
[R.min_clear_fwd, R.min_clear_ret] = clearances(P, t, p, phase);
R.max_gps_bias = max(vecnorm(bias(:, 1:2), 2, 2));
R.time_in_phase = accumarray(phase, [diff(t); 0], [23 1]);

%% ---------- summary ----------
L = {};
L{end + 1} = 'SkyScan Mission 2 - Simscape Multibody simulation';
L{end + 1} = sprintf('Mission completed: %s   time %.0f s (limit 15 min slot, script RTL at %d s)', yn(R.done), R.mission_time, P.max_mission_s);
L{end + 1} = sprintf('Payload: released %.2f m from the target code centre (final rest %.2f m)', R.drop_err, R.payload_on_target);
L{end + 1} = sprintf('Landing: %.2f m from the take-off point', R.land_err);
L{end + 1} = sprintf('Red-zone violations: %d', R.red_violations);
L{end + 1} = sprintf('Corridor clearance (drone edge to wall/obstacle): forward min %.2f m, return min %.2f m', R.min_clear_fwd, R.min_clear_ret);
L{end + 1} = sprintf('GPS bias up to %.2f m (corrected by the banner + wall centring)', R.max_gps_bias);
L{end + 1} = sprintf('Battery: %.0f %% used, min %.2f V, peak %.1f A;  max tilt %.0f deg', R.soc_used, R.min_voltage, R.max_current, R.max_tilt);
L{end + 1} = '';  L{end + 1} = 'Time per phase:';
for k = find(R.time_in_phase' > 0.05)
    L{end + 1} = sprintf('  %-16s %6.1f s', names{k}, R.time_in_phase(k)); %#ok<AGROW>
end
L{end + 1} = '';  L{end + 1} = 'Mission log:';
L = [L, reshape(logm, 1, [])];
fprintf('\n%s\n', strjoin(L, newline));
writelines(string(L(:)), fullfile('results', 'mission_summary.txt'));

%% ---------- figures ----------
cols = lines(8);
f1 = figure('Name', 'SkyScan 3D', 'Color', 'w', 'Position', [50 50 1200 700]);
draw_field(P, true);  hold on;
hd = plot3(p(:, 1), p(:, 2), p(:, 3), 'Color', [0.75 0.05 0.1], 'LineWidth', 1.6);
hp = plot3(pp(:, 1), pp(:, 2), pp(:, 3), 'Color', [1 0.55 0], 'LineWidth', 1.0);
hr = plot3(pp(end, 1), pp(end, 2), 0.05, 'p', 'MarkerSize', 16, 'MarkerFaceColor', [1 0.55 0], 'MarkerEdgeColor', 'k');
axis equal;  grid on;  view(-35, 32);  xlabel('x forward (m)');  ylabel('y left (m)');  zlabel('z (m)');
title(sprintf('SkyScan Mission 2 - %.0f s, drop error %.2f m', R.mission_time, R.drop_err));
legend([hd hp hr], {'drone', 'payload', 'payload rest'}, 'Location', 'northeast');
exportgraphics(f1, fullfile('results', 'mission_3d.png'), 'Resolution', 150);

f2 = figure('Name', 'SkyScan top view', 'Color', 'w', 'Position', [60 60 1300 650]);
draw_field(P, false);  hold on;
scatter(p(:, 1), p(:, 2), 6, phase, 'filled');  colormap(f2, turbo(23));  caxis([1 23]);
cb = colorbar;  cb.Ticks = 1:23;  cb.TickLabels = names;  cb.FontSize = 7;
plot(pe(:, 1), pe(:, 2), ':', 'Color', [0.4 0.4 0.4]);
axis equal;  grid on;  xlabel('x (m)');  ylabel('y (m)');
title('Top view, coloured by mission phase (dotted = GPS estimate)');
exportgraphics(f2, fullfile('results', 'mission_top.png'), 'Resolution', 150);

f3 = figure('Name', 'SkyScan timelines', 'Color', 'w', 'Position', [70 70 1200 900]);
tl = tiledlayout(5, 1, 'TileSpacing', 'compact');
nexttile;  plot(t, p(:, 3), 'LineWidth', 1.3);  hold on;  plot(t, spv(:, 3), '--');  ylabel('alt (m)');  grid on;
legend('true', 'setpoint');  shade_phases(t, phase, names);
nexttile;  plot(t, vecnorm(v(:, 1:2), 2, 2));  hold on;  plot(t, info(:, 8));  ylabel('speed / tilt');  legend('m/s', 'deg');  grid on;
nexttile;  plot(t, info(:, 1:4));  ylabel('motor thrust (N)');  grid on;  yline(P.T_max, 'r--');
nexttile;  yyaxis left;  plot(t, info(:, 5));  ylabel('pack V');  yyaxis right;  plot(t, 100 * info(:, 7));  ylabel('SOC %');  grid on;
nexttile;  yyaxis left;  plot(t, aux(:, 2));  ylabel('rope (m)');  yyaxis right;  plot(t, aux(:, 8));  ylabel('tension (N)');  grid on;
xlabel(tl, 'time (s)');
exportgraphics(f3, fullfile('results', 'mission_timelines.png'), 'Resolution', 150);

f4 = figure('Name', 'SkyScan corridors', 'Color', 'w', 'Position', [80 80 1200 500]);
draw_field(P, false);  hold on;
inC = phase == 7 | phase == 18;
plot(p(inC, 1), p(inC, 2), 'Color', [0.75 0.05 0.1], 'LineWidth', 1.5);
for s = [-1 1]
    plot(p(inC, 1), p(inC, 2) + s * P.half_w, ':', 'Color', [0.75 0.05 0.1]);
end
axis equal;  xlim([P.X0 - 1.5, P.X0 + P.Lc + 1.5]);  ylim([-P.W - 0.4, P.W + 0.4]);  grid on;
title(sprintf('Corridors: drone path and prop-tip envelope (min clearance fwd %.2f m, return %.2f m)', R.min_clear_fwd, R.min_clear_ret));
exportgraphics(f4, fullfile('results', 'mission_corridors.png'), 'Resolution', 150);
fprintf('\nfigures and summary saved in %s\n', fullfile(pwd, 'results'));
end

% ======================================================================
function [t, x] = getts(out, name)
ts = out.get(name);
if isa(ts, 'timeseries')
    t = ts.Time;  x = squeeze(ts.Data);
elseif isstruct(ts)
    t = ts.time;  x = ts.signals.values;
else
    t = (0:size(ts, 1) - 1)' * 0.05;  x = ts;
end
if size(x, 1) ~= numel(t), x = x'; end
end

function x = align_ts(out, name, t)
[ts, xs] = getts(out, name);
[ts, k] = unique(ts);
x = fillmissing(interp1(ts, xs(k, :), t, 'previous', 'extrap'), 'nearest');
end

function s = yn(b)
if b, s = 'YES'; else, s = 'NO'; end
end

function n = phase_names()
n = {'WAIT', 'TAKEOFF', 'START_QR', 'APPROACH_FWD', 'ALIGN_FWD', 'DESCEND_FWD', 'CORRIDOR_FWD', ...
     'CLIMB_SEARCH', 'SEARCH', 'INSPECT', 'DELIVER_CENTER', 'LOWER', 'RAISE', 'CLIMB_RETURN', ...
     'APPROACH_RET', 'ALIGN_RET', 'DESCEND_RET', 'CORRIDOR_RET', 'CLIMB_HOME', 'GO_HOME', 'LAND', 'DONE', 'RED_ESCAPE'};
end

function [cf, cr] = clearances(P, t, p, phase) %#ok<INUSL>
segs = [P.X0 P.W P.X0 + P.Lc P.W; P.X0 0 P.X0 + P.Lc 0; P.X0 -P.W P.X0 + P.Lc -P.W];
for i = 1:size(P.obst, 1)
    xa = P.obst(i, 1) - P.obst_t / 2;  xb = P.obst(i, 1) + P.obst_t / 2;  ya = P.obst(i, 2);  yb = P.obst(i, 3);
    segs = [segs; xa ya xb ya; xb ya xb yb; xb yb xa yb; xa yb xa ya]; %#ok<AGROW>
end
c = inf(size(p, 1), 1);
for k = 1:size(p, 1)
    if p(k, 1) < P.X0 - 0.3 || p(k, 1) > P.X0 + P.Lc + 0.3 || p(k, 3) > P.wall_h, continue; end
    d = inf;
    for i = 1:size(segs, 1)
        d = min(d, pt_seg(p(k, 1:2), segs(i, 1:2), segs(i, 3:4)));
    end
    c(k) = d - P.half_w;
end
cf = min(c(phase == 7));  cr = min(c(phase == 18));
if isempty(cf), cf = NaN; end
if isempty(cr), cr = NaN; end
end

function d = pt_seg(p, a, b)
ab = b - a;  s = max(0, min(1, dot(p - a, ab) / max(dot(ab, ab), 1e-12)));
d = norm(p - (a + s * ab));
end

function shade_phases(t, phase, names)
yl = ylim;  ch = [1; find(diff(phase) ~= 0) + 1];
for k = 1:numel(ch)
    text(t(ch(k)), yl(2), names{phase(ch(k))}, 'Rotation', 90, 'FontSize', 6, 'HorizontalAlignment', 'right', 'VerticalAlignment', 'bottom');
end
end

function draw_field(P, threeD)
box = @(x, y, w, h, c, a) patch([x x + w x + w x], [y y y + h y + h], c, 'FaceAlpha', a, 'EdgeColor', 'none');
box(P.zone(1), P.zone(2), P.zone(3) - P.zone(1), P.zone(4) - P.zone(2), [0.85 0.9 1], 0.4);  hold on;
r = P.red;  box(r(1), r(2), r(3) - r(1), r(4) - r(2), [0.9 0.1 0.12], 0.8);
for k = 1:size(P.qrs, 1)
    box(P.qrs(k, 1) - 0.5, P.qrs(k, 2) - 0.5, 1, 1, [0 0 0], 1);
    text(P.qrs(k, 1) + 0.7, P.qrs(k, 2), sprintf('Q%d', k), 'FontSize', 8);
end
box(P.start_qr(1) - 0.5, P.start_qr(2) - 0.5, 1, 1, [0 0 0], 1);
box(-0.45, -0.45, 0.9, 0.9, [0.3 0.3 0.3], 1);
box(P.X0 - 0.95, 0.07, 0.61, P.W - 0.14, [0 0.6 0.27], 1);  box(P.X0 - 0.95, -P.W + 0.07, 0.61, P.W - 0.14, [0.9 0.1 0.12], 1);
box(P.X0 + P.Lc + 0.34, -P.W + 0.07, 0.61, P.W - 0.14, [0 0.6 0.27], 1);  box(P.X0 + P.Lc + 0.34, 0.07, 0.61, P.W - 0.14, [0.9 0.1 0.12], 1);
for y = [P.W 0 -P.W]
    if threeD
        patch([P.X0 P.X0 + P.Lc P.X0 + P.Lc P.X0], [y y y y], [0 0 P.wall_h P.wall_h], [0.7 0.7 0.75], 'FaceAlpha', 0.35, 'EdgeColor', [0.5 0.5 0.5]);
    else
        plot([P.X0 P.X0 + P.Lc], [y y], 'k', 'LineWidth', 2);
    end
end
for i = 1:size(P.obst, 1)
    o = P.obst(i, :);
    if threeD
        xs = o(1) + P.obst_t / 2 * [-1 1 1 -1];
        patch(xs, [o(2) o(2) o(3) o(3)], 0.02 * ones(1, 4), [0.95 0.55 0.2]);
        patch([xs(1) xs(2) xs(2) xs(1)], [o(3) o(3) o(3) o(3)], [0 0 P.wall_h P.wall_h], [0.95 0.55 0.2], 'FaceAlpha', 0.8);
    else
        box(o(1) - P.obst_t / 2, o(2), P.obst_t, o(3) - o(2), [0.95 0.55 0.2], 1);
    end
end
end
