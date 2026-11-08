%SKYSCAN_RUN  Build (if needed) and run the full Mission 2 simulation, then make the report.
%   Team Ignite Knights 4.0 - SAE AeroTHON 2026.
%   Mechanics Explorer shows the 3D run while it simulates; the report figures and a summary
%   are saved in ./results.
clear skyscan_mission skyscan_controller skyscan_navsensor
if ~exist('SkyScanMission.slx', 'file')
    skyscan_build_model();
end
load_system('SkyScanMission');
fprintf('\n===== SkyScan Mission 2 - Simscape run =====\n');
tic;
out = sim('SkyScanMission');
fprintf('simulated in %.0f s (wall clock)\n', toc);
skyscan_report(out);
