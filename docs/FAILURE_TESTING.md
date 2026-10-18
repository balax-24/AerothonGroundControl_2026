# Failure testing guide

How to cause each failure on purpose, what the GCS should do, and which automated test covers it.
Do the hardware steps on the bench with **propellers removed**. Nothing in this guide was run on the
real Pi, CUAV X7+ or SIYI camera yet; the "Automated" column is what has actually been run.

## Automated tests

```bash
# backend + deploy scripts (from GCS/backend, with the venv active)
python -m pytest -q                     # 65 tests; deploy-script tests need pwsh (PWSH=/path/to/pwsh) or are skipped
# browser reliability test (from GCS/frontend, after npm run build; needs Playwright)
node e2e/reliability.e2e.mjs            # 23 checks; env PYTHON=<venv python>, CHROMIUM=<browser path> if needed
```

Last run: 2026-10-18 on Linux, Python 3.11, PowerShell 7.4.6: 65 passed, 23/23 browser checks passed.

## What to expect in every case

- The page never navigates away, never goes blank and never clears the mission you are editing.
- A bottom-right toast names the subsystem. Errors stay until fixed or dismissed; repeats raise a `×N` count instead of new toasts.
- Dismissing a toast hides it, automatic retries continue (Settings > Connections shows the attempt count), and recovery shows a green "reconnected" toast.
- Retry buttons show a spinner and are disabled while an attempt runs, then report the real result with a time.
- Flight-command buttons are disabled whenever MAVLink is not CONNECTED with a fresh heartbeat. Recovery never re-enables a command that was pending and never resends one.

## Scenarios

| # | Scenario | How to cause it | Expected | Automated |
|---|---|---|---|---|
| 1 | DNS failure | Deploy/Settings with host `no-such-pi.invalid`; or Windows can't resolve `ignite.local` | Pi chip ERROR, category "dns"; deploy stops at step 2 "name resolution" and suggests entering the IP | `test_1_dns_failure...`, `test_dns_failure` (pwsh) |
| 2 | SSH port unreachable | On the Pi: `sudo systemctl stop ssh`; or set SSH port 2 | "refused" (Pi up, SSH off) vs "timeout" (Pi off / other network); deploy stops at step 3 | `test_2_ssh_port_unreachable...`, `test_tcp_refused` (pwsh); timeout case run by hand against 10.255.255.1 |
| 3 | SSH auth failure | Wrong user in deploy settings (S), or wrong password 3 times | Deploy stops at step 4 "SSH authentication"; report shows `Permission denied`; laptop GCS unaffected. The browser only checks the SSH banner, so it shows "reachable, login not tested" | Run by hand against a local OpenSSH server (see below) |
| 4 | Pi reachable, service stopped | On the Pi: `sudo systemctl stop aerothon-gcs` | Pi (SSH) CONNECTED, Pi GCS service DISCONNECTED "service_stopped"; `Test-Pi.cmd` stops at the health check | `test_4_pi_reachable_but_service_stopped_then_13_restored` |
| 5 | No heartbeat | FC unpowered with USB still in, or wrong baud in `.env` | MAVLink CONNECTING "waiting for heartbeat", commands disabled, telemetry marked stale | `test_5_backend_up_but_no_heartbeat...` |
| 6 | MAVLink disconnect and reconnect | Unplug the FC USB, wait, plug back in | DISCONNECTED/RETRYING with backoff, then CONNECTED; link epoch increases so any command issued before the drop is refused (409) | `test_6_mavlink_disconnect_and_reconnect_states`, sim "link drop" fault on the Fly page |
| 7 | Camera down, telemetry fine | Unplug the camera Ethernet | Camera chip ERROR with the ffmpeg message, video panel shows retrying; map, telemetry and planning keep working | `test_7_camera_down..._and_8_tiles_offline` |
| 8 | Tiles unavailable | Disconnect the laptop from the internet | Tiles DEGRADED (cached) or DISCONNECTED, map banner; telemetry unaffected; tiles redraw when the internet returns | same test |
| 9 | WebSocket close and recover | Stop the backend (Ctrl+C / `systemctl stop`), start it again | "GCS backend unreachable" toast, commands disabled, reconnect with backoff, draft re-synced, success toast | `test_9_websocket_close_and_reconnect`, browser checks 16-21 |
| 10 | Repeated Retry clicks | Click Retry many times quickly | One attempt runs; extra clicks join it | `test_10_repeated_retry_never_runs_parallel_attempts`, browser check 5 |
| 11 | Dismiss toast while retries continue | Dismiss the Pi toast while the Pi is off | Toast stays hidden, attempt count keeps rising, success toast on recovery | browser checks 6-9 |
| 12 | Simulator while hardware is disconnected | Laptop OFFLINE mode, Settings > Connections > Switch to simulator, type SIM | Purple SIMULATED badge and frame; never happens automatically; a LIVE Pi backend refuses to switch | `test_12_simulator_only_by_explicit_switch_on_laptop`, `test_live_backend_never_switches_to_simulator`, browser check 14 |
| 13 | Network restored | Power the Pi / reconnect Wi-Fi after 1-4 | Next retry succeeds (no restart needed), backoff resets, green toast | `test_4_..._then_13_restored`, browser check 9 |
| 14 | Restart without replaying commands | Send a command, restart the backend, reload the page | No command is sent on startup or reconnect; an old request is refused as stale | `test_14_restart_and_reconnect_never_replay_commands`, browser check 22 |

Also covered: invalid host input is refused and never guessed (`test_host_and_port_validation_never_guesses`, `test_invalid_host_rejected`), backend shutdown is bounded while a camera stream is open (`test_shutdown_is_bounded_with_open_camera_stream`), and the diagnostics text contains no token (browser check 13).

## Deploy script, step by step

`scripts\Test-Pi.cmd` runs steps 1-4 and the health check without changing anything. `Deploy-GCS.cmd` exits 0 only after step 8 passes. Every run writes `deploy_logs\deploy-<time>.txt` with each step, exit codes, the last output lines and the manual commands.

| Step | Fails when | Category shown |
|---|---|---|
| 1 settings | Invalid host/user/port; ssh/scp/tar missing; `frontend\dist` missing | settings / local tools / local files |
| 2 name resolution | Host does not resolve within 6 s | name resolution |
| 3 TCP + banner | Refused, timeout (5 s), or no SSH banner | TCP connection (refused / timeout) |
| 4 SSH login | Unknown or changed host key, wrong password, no key | host key not trusted / host key changed / SSH authentication |
| 6 copy | scp fails | file transfer (or remote file write: permissions / disk full) |
| 7 install | exit 11 unpack, 12 install_pi.sh, 20 restart failed, 21 service not active | file transfer / dependency installation / service startup |
| 8 health | `/api/health` not answering within 30 s | service startup |

Tested on 2026-10-18 with PowerShell 7.4.6 on Linux, against a local OpenSSH 9.6 server with a test user and a stubbed `systemctl`: invalid host, DNS failure, TCP refused, TCP timeout, unknown host key (refused, nothing added to known_hosts), auth failure, check-only with the service down, check-only passing, install failing (exit 12), restart failing (20), service not staying active (21), service active but health check failing, and a full successful deploy. **Not run on Windows PowerShell 5.1 or against the real Pi.**

To repeat the SSH cases on a Linux machine: run `sshd` on a high port with a throwaway host key, then
`pwsh -File scripts/Deploy-GCS.ps1 -NonInteractive -PiHost 127.0.0.1 -SshPort 2222` (add `-CheckOnly` for the check).
`-NonInteractive` uses key login only and never prompts, so auth failures show up instead of a password prompt.
