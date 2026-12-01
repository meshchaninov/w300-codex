.syntax unified
.cpu arm926ej-s
.arm
.global bt_dte_owner_entry
.type bt_dte_owner_entry,%function
bt_dte_owner_entry:
 ldr r0, =bt_dte_owner_main
 bx r0
.size bt_dte_owner_entry,.-bt_dte_owner_entry
