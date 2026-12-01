.syntax unified
.cpu arm926ej-s
.arm
.global conversation_entry
.type conversation_entry,%function
conversation_entry:
 ldr r0, =conversation_main
 bx r0
.size conversation_entry,.-conversation_entry
