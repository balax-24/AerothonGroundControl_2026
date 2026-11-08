classdef Builder < handle
    %BUILDER  Small helper for building Simscape Multibody / Simulink models from code.
    properties
        mdl
        n = 0
        warns = {}
    end
    methods
        function o = Builder(mdl)
            o.mdl = mdl;
        end

        % ---------- blocks and ports ----------
        function h = add(o, lib, name, pos)
            o.n = o.n + 1;
            if nargin < 4 || isempty(pos), pos = [100 + 60 * mod(o.n, 30), 100 + 60 * floor(o.n / 30)]; end
            nm = name;
            if ~isempty(find_system(o.mdl, 'SearchDepth', 1, 'Name', nm)), nm = sprintf('%s_%d', name, o.n); end
            h = add_block(lib, [o.mdl '/' nm], 'Position', [pos, pos + [40 30]]);
        end
        function p = cp(~, h)
            ph = get_param(h, 'PortHandles');
            p = [ph.LConn ph.RConn];
        end
        function p = cp1(o, h)
            p = o.cp(h);  p = p(1);
        end
        function p = port(~, h, side, i)
            ph = get_param(h, 'PortHandles');
            if side == 'L', p = ph.LConn(i); else, p = ph.RConn(i); end
        end
        function p = out(~, h, i)
            ph = get_param(h, 'PortHandles');  p = ph.Outport(i);
        end
        function p = in(~, h, i)
            ph = get_param(h, 'PortHandles');  p = ph.Inport(i);
        end
        function pc(o, a, b)                        % physical connection
            add_line(o.mdl, a, b, 'autorouting', 'off');
        end
        function lh(o, a, b)                        % signal line between port handles
            add_line(o.mdl, a, b, 'autorouting', 'on');
        end
        function wire(o, sig, h, i)
            o.lh(sig, o.in(h, i));
        end
        function wireh(o, sig, h, i)
            o.lh(sig, o.in(h, i));
        end

        % ---------- parameters ----------
        function set(o, h, name, val)
            dp = get_param(h, 'DialogParameters');
            if ~isfield(dp, name)
                o.warns{end + 1} = sprintf('%s: no parameter %s', get_param(h, 'Name'), name);
                return
            end
            if iscell(val)
                e = dp.(name).Enum;
                nrm = @(s) lower(regexprep(s, '[\s_\-]', ''));
                if ~isempty(e)
                    en = cellfun(nrm, e, 'UniformOutput', false);
                    for c = val
                        k = find(strcmp(nrm(c{1}), en), 1);
                        if ~isempty(k), set_param(h, name, e{k}); return; end
                    end
                    o.warns{end + 1} = sprintf('%s.%s: none of {%s} in {%s}', get_param(h, 'Name'), name, strjoin(val, ','), strjoin(e, ','));
                    return
                end
                val = val{1};
            end
            try
                set_param(h, name, val);
            catch err
                o.warns{end + 1} = sprintf('%s.%s=%s: %s', get_param(h, 'Name'), name, val, err.message);
            end
        end

        % ---------- multibody pieces ----------
        function F = frame(o, name, parent, xyz, rotz)
            rt = o.add('sm_lib/Frames and Transforms/Rigid Transform', ['T_' name]);
            if any(xyz)
                o.set(rt, 'TranslationMethod', {'Cartesian'});
                o.set(rt, 'TranslationCartesianOffset', mat2str(xyz));
            end
            if rotz ~= 0
                o.set(rt, 'RotationMethod', {'StandardAxis', 'Standard Axis'});
                o.set(rt, 'RotationStandardAxis', {'+Z', 'Z'});
                o.set(rt, 'RotationAngle', num2str(rotz));
            end
            o.pc(parent, o.port(rt, 'L', 1));
            F = o.port(rt, 'R', 1);
        end
        function h = solid(o, kind, name, parent, xyz, rotz, dims, color, opacity, mass)
            F = o.frame(name, parent, xyz, rotz);
            switch kind
                case 'Brick'
                    h = o.add('sm_lib/Body Elements/Brick Solid', name);
                    o.set(h, 'BrickDimensions', mat2str(dims));
                case 'Cyl'
                    h = o.add('sm_lib/Body Elements/Cylindrical Solid', name);
                    o.set(h, 'CylinderRadius', num2str(dims(1)));  o.set(h, 'CylinderLength', num2str(dims(2)));
                case 'Sph'
                    h = o.add('sm_lib/Body Elements/Spherical Solid', name);
                    o.set(h, 'SphereRadius', num2str(dims(1)));
            end
            o.set(h, 'GraphicDiffuseColor', mat2str(color));
            if opacity < 1, o.set(h, 'GraphicOpacity', num2str(opacity)); end
            if nargin >= 10
                o.set(h, 'InertiaType', {'Calculate from Geometry', 'CalculateFromGeometry'});
                o.set(h, 'BasedOnType', {'Mass'});
                o.set(h, 'Mass', num2str(mass));
            end
            o.pc(F, o.cp1(h));
        end
        function h = fixedBox(o, W, name, c, dims, color, opacity)
            h = o.solid('Brick', name, W, c, 0, dims, color, opacity);
        end
        function s = sensors(o, tag, W, F, ~)
            % one Transform Sensor per quantity (unambiguous ports), world -> body
            s.p = o.sensVec(tag, W, F, {'SenseX', 'SenseY', 'SenseZ'}, 'm');
            s.v = o.sensVec(tag, W, F, {'SenseXDot', 'SenseYDot', 'SenseZDot'}, 'm/s');
            s.q = o.sensVec(tag, W, F, {'SenseQ'}, '1');
            s.w = o.sensVec(tag, W, F, {'SenseOmegaX', 'SenseOmegaY', 'SenseOmegaZ'}, 'rad/s');
        end
        function p = sensVec(o, tag, W, F, names, unit)
            outs = [];
            for k = 1:numel(names)
                ts = o.add('sm_lib/Frames and Transforms/Transform Sensor', ['S' tag '_' names{k}]);
                o.pc(W, o.port(ts, 'L', 1));
                o.pc(F, o.port(ts, 'R', 1));
                before = o.cp(ts);
                o.set(ts, names{k}, 'on');
                newp = setdiff(o.cp(ts), before);
                if isempty(newp), o.warns{end + 1} = ['no output port for ' names{k}]; continue; end
                ps = o.add('nesl_utility/PS-Simulink Converter', ['PS_' tag '_' names{k}]);
                o.set(ps, 'Unit', unit);
                o.pc(newp(1), o.port(ps, 'L', 1));
                outs(end + 1) = o.out(ps, 1); %#ok<AGROW>
            end
            if numel(outs) == 1
                p = outs;
            else
                mx = o.add('simulink/Signal Routing/Mux', ['Mux' tag names{1}]);
                set_param(mx, 'Inputs', num2str(numel(outs)));
                for k = 1:numel(outs), o.lh(outs(k), o.in(mx, k)); end
                p = o.out(mx, 1);
            end
        end
        function f = force(o, name, F, frame, isTorque, ~)
            h = o.add('sm_lib/Forces and Torques/External Force and Torque', ['F_' name]);
            before = o.cp(h);
            o.pc(F, before(1));
            if isTorque
                o.set(h, 'EnableTorque', 'on');
                o.set(h, 'TorqueResolutionFrame', {frame, [frame ' Frame'], [frame 'Frame']});
            else
                o.set(h, 'EnableForce', 'on');
                o.set(h, 'ForceResolutionFrame', {frame, [frame ' Frame'], [frame 'Frame']});
            end
            newp = setdiff(o.cp(h), before);
            f.h = h;  f.ps = newp(1);
        end
        function feed(o, sig, f, unit)
            c = o.add('nesl_utility/Simulink-PS Converter', ['SPS_' get_param(f.h, 'Name')]);
            o.set(c, 'Unit', unit);
            o.lh(sig, o.in(c, 1));
            o.pc(o.port(c, 'R', 1), f.ps);
        end

        % ---------- algorithms ----------
        function h = mfun(o, name, code, pos)
            h = o.add('simulink/User-Defined Functions/MATLAB Function', name, pos);
            ch = sfroot().find('-isa', 'Stateflow.EMChart', 'Path', [o.mdl '/' get_param(h, 'Name')]);
            ch.Script = sprintf(code);
        end
        function p = zoh(o, sig, Ts)
            z = o.add('simulink/Discrete/Zero-Order Hold', 'ZOH');
            set_param(z, 'SampleTime', Ts);
            o.lh(sig, o.in(z, 1));
            p = o.out(z, 1);
        end
        function log(o, sig, var)
            tw = o.add('simulink/Sinks/To Workspace', ['W_' var]);
            set_param(tw, 'VariableName', var, 'SampleTime', '0.05');
            try, set_param(tw, 'SaveFormat', 'Timeseries'); catch, end
            o.lh(sig, o.in(tw, 1));
        end
    end
end
