const messages:Record<string,string>={
 OWNER_LIVE_FINANCE_ONLY:'当前入口仍使用旧版账号限制，请刷新当前版本；新版已允许所有有效登录账号使用模型。',
 OWNER_LIVE_ACCOUNT_NOT_ALLOWED:'当前账号没有使用权限，请重新登录或联系管理员。',
 OWNER_LIVE_MANAGEMENT_FORBIDDEN:'当前账号可以使用模型，但没有管理共享模型开关的权限。',
 OWNER_LIVE_CALL_LIMIT:'调用额度已用完，请联系管理员。',
 OWNER_INVESTIGATION_LIMIT:'调查额度已用完，仍可查看已有报告。',
 OWNER_LIVE_COST_LIMIT:'费用额度已用完，请联系管理员。',
 OWNER_LIVE_EXPIRED:'服务授权已到期，请联系管理员。',
 OWNER_LIVE_DISABLED:'本次模型调用已主动停止，历史与知识库仍可浏览。',
 CALL_LIMIT:'模型请求次数已达到上限，不会自动追加。',BUDGET_EXCEEDED:'模型费用预算已到上限，不会继续请求。',
 RATE_LIMITED:'模型服务商暂时限流，请稍后手动重试。',QUESTION_RATE_LIMIT:'本地每分钟提问次数已到上限，请稍后再试。',
 TIMEOUT:'模型请求超时；没有自动重试，请查看调用记录后再决定是否重试。',
 AUTHENTICATION_FAILED:'模型服务商拒绝了凭据，请由负责人检查安全配置。',CREDIT_EXHAUSTED:'模型服务商账户额度不足，请负责人核对服务商账户。',
 CHAT_VERSION_CONFLICT:'这段对话已在其他页面更新，请重新选择对话或刷新后再提问。',
 CONVERSATION_BUSY:'当前对话还有请求正在处理，请等待完成。',
 INVALID_RESPONSE:'未得到可用回答，请稍后再试。',
 ANSWER_VALIDATION_FAILED:'回答引用未通过核验，请查看知识原文。',
 BUSINESS_ANSWER_VALIDATION_FAILED:'回答依据未通过核验，请查看原业务记录。',
 LIVE_AUTHORIZATION_REQUIRED:'调查服务尚未授权，仍可查看已有报告。'
}
export function modelError(error:unknown,fallback:string){
 const e=error as {info?:{code?:string|{code?:string};status?:number}}
 const detail=e?.info?.code,code=typeof detail==='string'?detail:detail?.code
 return code&&messages[code]?messages[code]:fallback
}

const blockedStates:Record<string,string>={
 LOCAL_REVIEW:'可按业务编号查询。',
 OWNER_LIVE_EXPIRED:'调查授权已到期，请联系管理员。',
 OWNER_LIVE_DISABLED:'调查服务已停用，请联系管理员。',
 OWNER_LIVE_CALL_LIMIT:'调用额度已用完，请联系管理员。',
 OWNER_LIVE_COST_LIMIT:'调用额度已用完，请联系管理员。',
 LIVE_BATCH_LIMIT:'调用额度已用完，请联系管理员。',
 BUDGET_EXCEEDED:'调用额度已用完，请联系管理员。',
 RATE_LIMITED:'服务繁忙，请稍后再试。',
 ROLE_RESTRICTED:'当前账号没有使用权限。',
 OWNER_LIVE_ACCOUNT_NOT_ALLOWED:'当前账号没有使用权限。',
 LIVE_DISABLED_STAGE_7_1D_2:'当前环境仅可查看已有报告。',
 LIVE_CREDENTIAL_NOT_CONFIGURED:'服务尚未配置，请联系管理员。',
 LIVE_PROVIDER_NOT_READY:'服务尚未配置，请联系管理员。',
 OWNER_LIVE_KEY_NOT_CONFIGURED:'服务尚未配置，请联系管理员。',
 LIVE_CREDENTIAL_ROTATION_REQUIRED:'服务配置需要更新，请联系管理员。',
 STATUS_UNAVAILABLE:'服务状态加载失败，请刷新页面。',
}

export function modelAvailability(state?:string){
 if(!state)return '正在检查服务…'
 if(state==='READY')return ''
 return blockedStates[state]||'服务暂不可用，请稍后再试。'
}
