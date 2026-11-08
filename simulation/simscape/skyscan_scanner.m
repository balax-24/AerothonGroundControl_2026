function [u_t, ahead, uL, uR, seen] = skyscan_scanner(P, pt, yaw, c_rel)
%SKYSCAN_SCANNER  TFmini-S on the servo: 37 beams over +-90 deg (one sweep), ray-cast against the
%   corridor walls and obstacles. Lateral values are "left of travel" (m), relative to the drone.
%   c_rel = where the corridor centre line should be (prior from the banner fix), used when a wall
%   is not seen. Returns the lateral target u_t (corridor centre, or the centre of the free gap
%   past an obstacle), the nearest obstacle ahead, the wall offsets and seen = [left right].
segs = field_segments(P);
ang = deg2rad(-90:5:90);
pts = zeros(numel(ang), 2);
for i = 1:numel(ang)
    th = yaw + ang(i);
    r = raycast(pt(1:2)', [cos(th) sin(th)], segs, P.lidar_range) + P.lidar_sigma * randn;
    pts(i, :) = [r * cos(ang(i)), r * sin(ang(i))];     % body frame: x forward, y left
end
side = abs(pts(:, 1)) < 0.6 & abs(pts(:, 2)) < 3.0;    % beside us, within a plausible corridor
L = pts(side & pts(:, 2) > 0, 2);  R = pts(side & pts(:, 2) < 0, 2);
seen = [~isempty(L), ~isempty(R)];
% a missing wall is inferred from the known width (never from the 12 m max range)
if seen(1), uL = min(L); elseif seen(2), uL = max(R) + P.W; else, uL = c_rel + P.W / 2; end
if seen(2), uR = max(R); else, uR = uL - P.W; end
if ~seen(1) && seen(2), uL = uR + P.W; end
u_t = (uL + uR) / 2;
% obstacle faces ahead, inside the corridor (closer than the walls)
front = pts(:, 1) > 0.25 & pts(:, 1) < P.stop_dist & pts(:, 2) < uL - 0.08 & pts(:, 2) > uR + 0.08;
ahead = inf;
if any(front)
    ahead = min(pts(front, 1));
    lo = uR + P.half_w + P.side_margin;  hi = uL - P.half_w - P.side_margin;
    blocked = sort(pts(front, 2));
    edges = [lo; blocked(:); hi];
    best = -inf;  u_best = u_t;
    for i = 1:numel(edges) - 1
        a = edges(i);  b = edges(i + 1);
        if i > 1, a = a + P.half_w + P.side_margin; end
        if i < numel(edges) - 1, b = b - P.half_w - P.side_margin; end
        if b - a > best, best = b - a;  u_best = (a + b) / 2; end
    end
    if best > -0.05, u_t = u_best; end
end
end

function segs = field_segments(P)
x0 = P.X0;  x1 = P.X0 + P.Lc;
segs = [x0 P.W x1 P.W;  x0 0 x1 0;  x0 -P.W x1 -P.W];
for i = 1:size(P.obst, 1)
    xa = P.obst(i, 1) - P.obst_t / 2;  xb = P.obst(i, 1) + P.obst_t / 2;  ya = P.obst(i, 2);  yb = P.obst(i, 3);
    segs = [segs; xa ya xb ya; xb ya xb yb; xb yb xa yb; xa yb xa ya]; %#ok<AGROW>
end
end

function r = raycast(o, d, segs, rmax)
r = rmax;
for i = 1:size(segs, 1)
    a = segs(i, 1:2);  e = segs(i, 3:4) - a;
    den = d(1) * (-e(2)) - d(2) * (-e(1));
    if abs(den) < 1e-9, continue; end
    w = a - o;
    tt = (w(1) * (-e(2)) - w(2) * (-e(1))) / den;
    s = (d(1) * w(2) - d(2) * w(1)) / den;
    if tt > 0 && s >= 0 && s <= 1 && tt < r, r = tt; end
end
end
