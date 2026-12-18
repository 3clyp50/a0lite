persistent bash per session, default 0, starts in cwd
batch related steps, parallel calls need distinct sessions
sample large inputs, compute in shell, filter output
if running use same session, omit command to wait
reset replaces session before command, \u0003 for Ctrl+C to interrupt and keep session
background notifies on completion, ends with agent, nohup to detach
