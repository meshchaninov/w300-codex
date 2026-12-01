/* Experimental ElfPack application, NOT a firmware image or installer.
 * ABI references: justdanpo/elfpack-se include/Lib_Clara.h,
 * helloworld.asm/hello.asm and Library/w300_r4ea031.lib.vkp.
 * Runs only after a compatible ElfPack + function library is installed.
 * All code/data references are PC-relative; no fixed firmware addresses.
 */
.syntax unified
.arch armv4t
.arm
.section .text,"ax",%progbits
.global _start
.type _start,%function
_start:
    push {r4, lr}

    adr r0, message
    mov r1, #0                 /* ENC_UCS2 */
    ldr r2, any_length
    swi 0x15d                  /* TextID_Create */

    mov r1, r0
    ldr r0, empty_text
    ldr r2, no_image
    mov r3, #1
    mov r4, #0
    push {r4}                  /* BOOK * = NULL */
    push {r4}                  /* timeout = 0 */
    swi 0x257                  /* MessageBox */
    add sp, sp, #8

    swi 0x8104                 /* mfree_adr: address of ElfPack's free wrapper */
    adr r1, _start             /* start of allocated PT_LOAD segment */
    swi 0x108                  /* SUBPROC(mfree_adr(), ELF_BEGIN), deferred */

    mov r0, #0
    pop {r4, pc}
.size _start, .-_start
.balign 4
any_length: .word 0xffff
empty_text: .word 0x6fffffff
no_image: .word 0xffff
message:
    .hword 'H','e','l','l','o',' ','f','r','o','m',' ','C','o','d','e','x','!',0

