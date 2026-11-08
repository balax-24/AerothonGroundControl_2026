% Probe Simscape Multibody block names, parameters and ports on this MATLAB release.
mdl = 'probe_tmp';
if bdIsLoaded(mdl), close_system(mdl, 0); end
new_system(mdl); load_system('sm_lib'); load_system('nesl_utility');
libs = {'sm_lib/Frames and Transforms/World Frame', 'sm_lib/Utilities/Mechanism Configuration', ...
        'nesl_utility/Solver Configuration', 'sm_lib/Joints/6-DOF Joint', 'sm_lib/Body Elements/Brick Solid', ...
        'sm_lib/Body Elements/Cylindrical Solid', 'sm_lib/Frames and Transforms/Rigid Transform', ...
        'sm_lib/Forces and Torques/External Force and Torque', 'sm_lib/Frames and Transforms/Transform Sensor', ...
        'nesl_utility/Simulink-PS Converter', 'nesl_utility/PS-Simulink Converter', 'sm_lib/Body Elements/Spherical Solid'};
out = {};
for i = 1:numel(libs)
    try
        b = add_block(libs{i}, [mdl '/b' num2str(i)]);
        ph = get_param(b, 'PortHandles');
        dp = fieldnames(get_param(b, 'DialogParameters'));
        out{end+1} = sprintf('%s | L%d R%d In%d Out%d | %s', libs{i}, numel(ph.LConn), numel(ph.RConn), ...
            numel(ph.Inport), numel(ph.Outport), strjoin(dp', ','));
    catch e
        out{end+1} = sprintf('%s | ERROR %s', libs{i}, e.message);
    end
end
writelines(string(out'), 'probe_out.txt');
close_system(mdl, 0);
disp('probe done');
