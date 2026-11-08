function P = skyscan_params()
%SKYSCAN_PARAMS  Vehicle, field and mission parameters for the SkyScan Mission 2 Simscape model.
%   Team Ignite Knights 4.0 - SAE AeroTHON 2026. World frame: x = forward (away from take-off),
%   y = left, z = up, origin = take-off pad centre. Field layout = print/WHERE_EACH_BANNER_GOES.pdf.
%   Numeric only (used by code-generated MATLAB Function blocks).

P.g = 9.80665;

%% ---------------- vehicle (design report) ----------------
P.m_drone   = 1.80;                         % kg, without payload (report AUW ~1.9 kg incl. payload)
P.J         = diag([0.0383 0.0319 0.0361]); % kg m^2 roll, pitch, yaw (SolidWorks, report)
wb = 0.5515;  W = 1.65;  hfov = deg2rad(80);  a = wb / 2 * cosd(45);
P.wheelbase = wb;                       % m motor to motor, diagonal
P.arm       = wb / 2;              % m centre to motor
P.a         = a;             % m motor x/y offset (quad X)
P.prop_r    = 0.165;                        % m (13 in props)
P.T_max     = 13.6;                         % N per motor (MN2806 650KV, 13x4.4, 4S: 1.39 kgf)
P.tau_m     = 0.045;                        % s motor/prop time constant
P.k_q       = 0.016;                        % m  yaw reaction torque per newton of thrust
P.c_drag    = 0.30;                         % N/(m/s) linear body drag
P.gear_h    = 0.25;                         % m CG height above the feet
P.hook_z    = -0.08;                        % m hook below the CG
P.half_w    = 0.36;                         % m half width incl. props (X frame, 13 in)
% motors: [x y spin] spin +1 = reaction torque +z (ArduPilot quad X order)
P.motors = [ a -a -1;  -a  a -1;   a  a  1;  -a -a  1];

%% ---------------- battery: 4S 5200 mAh ----------------
P.bat_cells = 4;  P.bat_Ah = 5.2;  P.bat_R = 0.018 * 4;   % ohm pack
P.rho = 1.225;  P.FoM = 0.55;  P.eta_drive = 0.72;  P.P_avionics = 12;   % W (Pi 5, FC, camera, radio)

%% ---------------- payload + winch ----------------
P.m_pay   = 0.100;                          % kg, organisers' 10 x 5 x 5 cm block
P.pay_dim = [0.10 0.05 0.05];
P.rope_k  = 900;   P.rope_c = 6;            % N/m, N s/m (braided line, short)
P.L0      = 0.04;                           % m rope when stowed
P.winch_down = 0.22;  P.winch_up = 0.30;    % m/s
P.gnd_k = 6000;  P.gnd_c = 120;  P.gnd_mu_c = 8;          % ground contact (penalty)

%% ---------------- controller (GUIDED-like cascade) ----------------
P.Ts_ctrl = 0.004;  P.Ts_mission = 0.05;
P.Kp_pos  = [1.0 1.0 1.2];   P.v_max_xy = 2.5;  P.v_up = 1.5;  P.v_dn = 1.0;
P.Kp_vel  = [2.2 2.2 3.0];   P.Ki_vel = [0.4 0.4 0.8];
P.tilt_max = deg2rad(25);
P.Kp_att  = [5 5 2.5];       P.Kp_rate = [16 16 8];          % 1/s: attitude error -> rate, rate error -> ang. accel

%% ---------------- environment ----------------
P.wind      = [1.2 -0.6 0];                 % m/s steady
P.gust_amp  = [0.8 0.8 0.2];  P.gust_w = [0.31 0.23 0.5];
P.gps_sigma = 0.30;  P.gps_tau = 25;        % m random-walk bias, s correlation time
P.seed      = 7;

%% ---------------- field (metres) ----------------
P.W  = W;  P.Lc = 10.0;  P.X0 = 4.0;  P.wall_h = 2.4;  P.wall_t = 0.05;
P.yF = W / 2;   P.yR = -W / 2;          % corridor centre lines (forward / return)
% return-corridor obstacles [x_centre, y_min, y_max] (foam boards, 0.2 m thick, full height)
P.obst = [ 6.5  -W        -W + 0.60;
           9.0  -0.60        0;
          11.5  -W        -W + 0.60];
P.obst_t = 0.20;
P.start_qr = [1.0 0];
P.qrs = [19 6; 24 -5; 28 3; 33 -7; 31 8; 21 -2];   % Q1..Q6 centres
P.target_id = 3;                            % start code = Q3's pattern (print M2-07)
P.red = [25.5 4.5 28.85 7.85];              % red zone [xmin ymin xmax ymax] (10 ft)
P.zone = [16 -10 36 10];                    % delivery zone [xmin ymin xmax ymax]
P.survey_err = [0.25 -0.30];                % m error of the recorded corridor points (GPS)

%% ---------------- mission (config.yaml) ----------------
P.takeoff_alt = 5.0;  P.corridor_alt = 2.0;  P.search_alt = 10.0;  P.confirm_alt = 6.0;
P.drop_alt = 5.0;  P.home_alt = 4.0;  P.hover_decode = 1.5;  P.approach_back = 4.0;
P.corr_speed = 0.5;  P.stop_dist = 1.8;  P.side_margin = 0.10;
P.hfov = hfov;  P.vfov = 2 * atan(tan(hfov / 2) * 9 / 16);
P.min_sim = 0.79;  P.red_margin = 1.5;  P.center_tol = 0.20;
P.max_mission_s = 810;
P.lidar_range = 12;  P.lidar_sigma = 0.02;
end
