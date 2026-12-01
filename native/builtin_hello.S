/* W300 R4EA031 GENERIC_JE: native menu handler stored in NOR flash.
 * ABI verified against MAIN's table getter 45281fd0 and dispatchers
 * 45281acc (execute), 45281b04 (availability), 45281b44 (labels).
 * Unlike hello.S, this built-in application requires no ElfPack.
 */
.syntax unified
.arch armv4t
.thumb
.section .text,"ax",%progbits
.global codex_entry, codex_menu_id
.type codex_entry,%function
.thumb_func
codex_entry:
    push {r4, lr}
    cmp r0, #0
    beq done
    ldrb r1, [r0, #10]
    cmp r1, #2
    beq available
    cmp r1, #0
    bne done
    adr r0, message
    movs r1, #0
    ldr r2, any_length
    ldr r3, textid_create
    bl call_r3
    movs r1, r0
    ldr r0, empty_text
    ldr r2, any_length
    movs r3, #1
    movs r4, #0
    push {r4}
    push {r4}
    ldr r4, message_box
    bl call_r4
    add sp, #8
done:
    movs r0, #0
    pop {r4, pc}
available:
    movs r1, #1
    strb r1, [r0, #20]
    b done
call_r3:
    bx r3
call_r4:
    bx r4
.balign 4
any_length: .word 0xffff
empty_text: .word 0x6fffffff
textid_create: .word 0x45286a45
message_box: .word 0x454bb6e9
message:
    .hword 'H','e','l','l','o',' ','f','r','o','m',' ','C','o','d','e','x',0
.balign 4
codex_menu_id:
    .hword 'C','o','d','e','x','N','a','t','i','v','e',0
