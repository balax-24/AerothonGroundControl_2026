@echo off
REM SkyScan - test both missions on Mission Planner's simulator (SITL)
REM
REM Before running:
REM   1. Mission Planner -> Simulation tab -> Multirotor -> start it, wait until it connects
REM      and shows a GPS fix on the map.
REM   2. The simulated drone must be on the ground and DISARMED (land it between runs).
REM
REM Then double-click this file and pick a mission. Watch the drone on Mission Planner's map;
REM messages show in Mission Planner's Messages tab ("PI: ..." for Mission 2, "M1: ..." for Mission 1).
REM
REM Connection: the simulator's spare serial port TCP 5762 (= TELEM2 on the real FC).

cd /d "%~dp0"
:menu
echo.
echo  SkyScan simulator tests
echo  -----------------------
echo   1  Mission 2 - full autonomous mission (take-off, start code, corridors, search, delivery, land)
echo   2  Mission 2 - from the delivery zone only (search, delivery, return corridor, land)
echo   3  Mission 1 - course demo (flies the manual course at each obstacle's real height)
echo   Q  quit
echo.
set /p pick=Choose 1, 2, 3 or Q:
if /i "%pick%"=="1" goto m2
if /i "%pick%"=="2" goto m2zone
if /i "%pick%"=="3" goto m1
if /i "%pick%"=="q" goto end
goto menu

:m2
REM field layout from config.yaml (handout sizes), simulated camera + rangefinder,
REM the real pattern matcher on drawn codes. Log + collision check in logs\<time>\.
python -m skyscan.main --sim --go --config-geometry --fc tcp:127.0.0.1:5762
goto done

:m2zone
python -m skyscan.main --sim --go --config-geometry --from-zone --fc tcp:127.0.0.1:5762
goto done

:m1
python tools\m1_course_demo.py --fc tcp:127.0.0.1:5762
goto done

:done
echo.
echo Finished. Mission 2: look for "landed" / "mission complete" and the line
echo "SIM corridor clearance: closest prop tip ..." (below 0 = the props would have hit something).
echo Land / disarm the simulated drone before the next run.
goto menu

:end
