/* W300 R4EA031 only. Separate from frozen Hello v1.
 * ServiceMenu_SpeakerTest_Play at vtable +0xa4 selects audio type 27 for
 * speaker_type 0 (earpiece), 26 for type 1. Use a permanent observer because
 * firmware completion unconditionally invokes its callback at offset 0x3c.
 * Only the fixed 5-second USB reply file is played. No telephony/GDFS calls.
 */
.syntax unified
.arch armv4t
.thumb
.section .text,"ax",%progbits
.global ear_entry, ear_menu_id, observer, observer_vtable, noop, audio_path
.type ear_entry,%function
.thumb_func
ear_entry:
    push {r4, lr}
    cmp r0, #0
    beq done
    ldrb r1, [r0, #10]
    cmp r1, #2
    beq available
    cmp r1, #0
    bne done
    ldr r3, audio_init
    bl call_r3
    cmp r0, #0
    beq failed
    ldr r4, [r0]
    adds r4, #0xa4
    ldr r4, [r4]
    adr r1, observer
    movs r2, #0
    movs r3, #0
    sub sp, #16
    adr r2, audio_path
    str r2, [sp, #0]
    movs r2, #0
    str r2, [sp, #4]  /* EARPIECE */
    str r2, [sp, #8]  /* No output handle retained */
    str r2, [sp, #12] /* alignment */
    bl call_r4
    add sp, #16
    cmp r0, #0
    blt failed
    adr r0, started
    b message
failed:
    adr r0, failure
message:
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
.thumb_func
noop:
    movs r0, #0
    bx lr
.balign 4
audio_init: .word 0x450db95d
textid_create: .word 0x45286a45
message_box: .word 0x454bb6e9
any_length: .word 0xffff
empty_text: .word 0x6fffffff
observer: .word observer_vtable
observer_vtable:
    .word 0
    .rept 15
    .word noop
    .endr
.balign 4
audio_path:
    .hword '/','u','s','b','/','a','u','d','i','o','/','c','o','d','e','x','-','r','e','p','l','y','-','0','1','.','m','p','3',0
.balign 4
started:
    .hword 'E','a','r','p','i','e','c','e',' ','t','e','s','t',0
.balign 4
failure:
    .hword 'A','u','d','i','o',' ','u','n','a','v','a','i','l','a','b','l','e',0
.balign 4
ear_menu_id:
    .hword 'C','o','d','e','x','E','a','r',0
