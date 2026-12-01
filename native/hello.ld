/* ElfPack rejects unknown program segment types: emit exactly one PT_LOAD.
 * Its PatchDynConst reads two counts backwards from the END of the image.
 */
OUTPUT_FORMAT("elf32-littlearm")
OUTPUT_ARCH(arm)
ENTRY(_start)
PHDRS { image PT_LOAD FLAGS(7); }
SECTIONS {
    . = 0;
    .text : {
        *(.text)
        . = ALIGN(4);
        LONG(0); /* dynamic constant count */
        LONG(0); /* dynamic page count */
    } :image
    /DISCARD/ : { *(.ARM.attributes) *(.comment) *(.note*) }
}

