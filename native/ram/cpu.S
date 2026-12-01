.syntax unified
.cpu arm926ej-s
.arm
.global ram_cpu_mode
.type ram_cpu_mode,%function
ram_cpu_mode:
 mrs r0,cpsr
 and r0,r0,#31
 bx lr
.size ram_cpu_mode,.-ram_cpu_mode
