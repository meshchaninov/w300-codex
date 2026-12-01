.syntax unified
.cpu arm926ej-s
.arm
.global bt_owner_entry
.type bt_owner_entry,%function
bt_owner_entry:
 ldr r0, =bt_owner_main
 bx r0
.size bt_owner_entry,.-bt_owner_entry
