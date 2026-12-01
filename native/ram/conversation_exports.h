#ifndef CODEX_CONVERSATION_EXPORTS_H
#define CODEX_CONVERSATION_EXPORTS_H
#include "conversation_owner.h"
typedef struct {
    int (*create)(ConversationOwner*);
    int (*request)(ConversationOwner*,u32);
} ConversationExports;
int conversation_resolve(ConversationOwner*,ConversationExports*);
int conversation_validate(const ConversationOwner*,ConversationExports*);
#endif
