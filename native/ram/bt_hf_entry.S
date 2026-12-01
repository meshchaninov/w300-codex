.syntax unified
.cpu arm926ej-s
.arm
.global bt_hf_owner_entry
.type bt_hf_owner_entry,%function
bt_hf_owner_entry:
 ldr r0, =bt_hf_owner_main
 bx r0
.size bt_hf_owner_entry,.-bt_hf_owner_entry
