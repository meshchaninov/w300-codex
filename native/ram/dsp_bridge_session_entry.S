.syntax unified
.cpu arm926ej-s
.arm
.global dsp_session_entry
.type dsp_session_entry,%function
dsp_session_entry:
 ldr r0, =dsp_session_main
 bx r0
.size dsp_session_entry,.-dsp_session_entry
