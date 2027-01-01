'use strict';
/* 148AI creator workspace (M5-UX01).
   Uses only existing V28 endpoints plus the plan step
   (POST /api/v28/projects/{id}/build-contracts). Never shows a preview,
   publish result or cost that the backend did not report. */

const T = {
  he: {
    skip:'דילוג לתוכן', projects:'פרויקטים', manage:'ניהול', logout:'התנתקות',
    hero:'תארו את אפליקציית הווב שלכם.', lead:'148AI מתכננת, בונה, בודקת ומציגה אותה.',
    how1:'כותבים מה האפליקציה צריכה לעשות ולמי.', how2:'מקבלים תוכנית ועלות מקסימלית, ומאשרים.',
    how3:'צופים בבנייה, בודקים בתצוגה מקדימה, משנים ומורידים את הקוד.',
    signinTitle:'כניסה לחשבון', email:'אימייל', password:'סיסמה', passwordHint:'לפחות 10 תווים.', showPassword:'הצגת סיסמה', hidePassword:'הסתרת סיסמה',
    login:'כניסה', register:'יצירת חשבון חינם',
    firstProject:'הפרויקט הראשון שלכם', projectName:'שם הפרויקט', createProject:'יצירת פרויקט',
    request:'מה תרצו לבנות?', build:'המשך', planHint:'שום בנייה ושום חיוב לא מתחילים לפני שתאשרו סיכום ועלות.',
    expandWriting:'הרחבת אזור הכתיבה', collapseWriting:'חזרה לשורת כתיבה רגילה', writingDialog:'כתיבת בקשה ארוכה',
    modeLegend:'איך תרצו להמשיך?', modeGuided:'שיחה מודרכת', modeGuidedHint:'נשאל כמה שאלות קצרות — גם על צבעים, גופן וסגנון. אפשר לענות "אין לי העדפה".',
    modeRecommend:'המערכת תמליץ ותבחר', modeRecommendHint:'נבחר עבורכם לפי מה שכתבתם, ותראו הכול בסיכום לפני אישור.',
    discTitle:'בואו נדייק את הבקשה', discProgress:(a, r) => `${a} החלטות · נשארו ${r}`, why:'למה שואלים: ',
    delegate:'אין לי העדפה — בחרו עבורי', delegateWill:v => `(נבחר: ${v})`, suggestedFromRequest:'(לפי מה שכתבתם)',
    next:'המשך', skipGroup:'דלגו על השאלות האלה', pauseNote:'הכול נשמר. אפשר לחזור ולהמשיך גם אחרי רענון או ממכשיר אחר.',
    decided:'מה כבר החלטנו', change:'שינוי', save:'שמירה', cancel:'ביטול', needAnswer:q => `צריך תשובה ל: ${q}`,
    discDone:'סיימנו. זה הסיכום — בדקו אותו לפני אישור.', showSummary:'הצגת הסיכום והעלות',
    src_message:'מהבקשה שלכם', src_answer:'התשובה שלכם', src_delegated:'נבחר עבורכם', src_default:'ברירת מחדל',
    sumGoal:'המטרה', sumIncluded:'כלול', sumExcluded:'לא כלול בשלב זה', semanticTitle:'כך פירשנו את הבקשה', semanticIncluded:'נדרש במוצר', semanticExcluded:'לא התבקש', semanticUncertain:'צריך הבהרה', sumAssumptions:'החלטות שבחרנו עבורכם (אפשר לשנות)',
    updateRequest:'עדכן את הבקשה', approveBuild:'לאשר ולהתחיל לבנות', approvalExpired:'האישור פג. בדקו את הסיכום ואשרו שוב.',
    builtTitle:'מה נבנה עד עכשיו', newBuild:'מוצר חדש בפרויקט חדש', newProjectPlus:'+ פרויקט חדש', newProjectHint:'לכל מוצר פרויקט משלו. תנו לו שם, ואז תתארו מה לבנות.', nameRequired:'צריך לתת לפרויקט שם.', builtVersion:'גרסה נוכחית', files:'קבצים',
    progress:'התקדמות הבנייה', modifyTitle:'מה תרצו לשנות?', modifySend:'שליחת שינוי', versions:'גרסאות',
    evidence:'פרטים טכניים ועדויות', refresh:'רענון', openTab:'פתיחה בחלון חדש',
    noPreview:'כאן תופיע האפליקציה אחרי שהבנייה תסתיים.', download:'הורדת קוד המקור (ZIP)', publish:'פרסום',
    publishNotConfigured:'העלאה לאוויר עוד לא זמינה. אפשר להוריד את הקוד ולבדוק בתצוגה המקדימה.',
    manageProject:'ניהול פרויקט', rename:'שינוי שם', saveName:'שמירת השם', archive:'העברה לארכיון',
    newProject:'פרויקט חדש', close:'סגירה',
    promptPlaceholder:'לדוגמה: מערכת לניהול תורים למספרה, עם יומן לספרים, הזמנה עצמית ללקוחות ותזכורות במייל.',
    propTitle:'ההצעה שלכם', propLooks:'ככה זה ייראה', propGeneric:'הצעה כללית', propEstimate:'הערכה', propPrice:'מחיר לבנייה', propIncluded:'כלול', propExcluded:'לא כלול', propFacts:'הפרטים שלכם, כמו שכתבתם', propApprove:'לאשר ולהתחיל לבנות', propChange:'שנה משהו', propEdit:'שנה', propUp:'הזז למעלה', propDown:'הזז למטה', propRemove:'הסר', propSave:'שמור', propUndo:'בטל את השינוי האחרון', propApproving:'מאשרים ומתחילים לבנות…', propNotYet:'ההצעה עוד לא מוכנה: נשלים את הפרטים בשיחה.',
    planTitle:'התוכנית', understood:'מה הבנו', roles:'משתמשים', data:'נתונים', integrations:'חיבורים',
    capabilities:'יכולות שהבנייה צריכה', infrastructure:'מה שהאפליקציה צריכה', cost:'עלות',
    dismissBtn:'לא ביקשתי את זה', dismissedTitle:'הסרתם מהתוכנית', dismissRestore:'החזר', dismissSaving:'מעדכנים את התוכנית…',
    dismissStillNeeded:'אי אפשר להסיר את זה: משהו אחר בתוכנית צריך את זה.', dismissFailed:'לא הצלחנו להסיר. נסו שוב.',
    dismissRemoved:n=>`הסרנו מהתוכנית: ${n}. המחיר עודכן.`, dismissRestored:n=>`החזרנו לתוכנית: ${n}. המחיר עודכן.`,
    dismissApproveAgain:' כדי להתחיל לבנות צריך לאשר את התוכנית שוב: הכפתור למטה.', dismissReady:' אפשר להתחיל לבנות.', dismissStillBlocked:' התוכנית עדיין חסומה: ',
    estimated:'הערכה', maximum:'מקסימום מאושר', questions:'שאלות לפני שמתחילים', blockersTitle:'מה חוסם כרגע',
    creditsRequired:'מחיר הבנייה (יורד מהיתרה שלכם)', creditsRemaining:'היתרה שלכם', quoteStatus:'המחיר',
    confirm:'לאשר ולהתחיל לבנות', editRequest:'עריכת הבקשה', costUnknown:'לא ניתן לחשב',
    byPipeline:'בתוך הבנייה', byProvider:'שירות חיצוני', required:'נדרש', optional:'רשות',
    st_LIVE:'פעיל', st_PARTIAL:'מוגדר, לא נבדק', st_NOT_CONFIGURED:'לא מוגדר', st_BLOCKED:'חסום',
    st_SELF_CONTAINED:'מובנה באפליקציה', st_PRICED:'מאושר', st_UNKNOWN:'עוד אין מחיר', st_NOT_AUTHORIZED:'לא מאושר',
    stepPlanning:'תכנון', stepContract:'חוזה בנייה', stepInfra:'בסיס', stepAssets:'נכסים (אייקון ותמונות)',
    stepGenerate:'יצירת קוד, בנייה, בדיקות ותיקונים', stepGates:'בדיקות איכות, אבטחה וזכויות', stepPreview:'תצוגה מקדימה',
    noteGenerate:'הבנייה, הבדיקות והתיקונים רצים בשלב אחד. מספר סבבי התיקון מדווח בסיום.',
    repairs:n=>`סבבי תיקון: ${n}`, queued:'ממתין בתור', queuedNext:'ממתין בתור: הבנייה שלך הבאה בתור', queuedAhead:n=>`ממתין בתור: ${n === 1 ? 'עבודה אחת' : n + ' עבודות'} לפני הבנייה שלך`, started:'הבנייה התחילה', buildReady:'הבנייה הסתיימה בהצלחה.',
    buildFailed:'הבנייה נכשלה',
    openDraftPreview:'פתח את הטיוטה בתצוגה (לא עברה את כל הבדיקות)',
    stopBuild:'עצירת הבנייה', stopChange:'עצירת השינוי', stopChangeConfirm:'לעצור את השינוי? נחויב רק על מה שכבר נוצל.', modCancelled:'השינוי נעצר.', stopConfirm:'לעצור את הבנייה? נחויב רק על מה שכבר נוצל, והגרסה לא תיווצר.',
    stopping:'העצירה תתבצע בסיום הצעד הנוכחי. בדרך כלל זה לוקח כמה דקות, אבל צעד ארוך של המודל יכול להימשך עד שעה.', buildCancelled:'הבנייה נעצרה. נחויב רק על מה שכבר נוצל.',
    liveLog:'מה קורה עכשיו', logEmpty:'מתכוננים לבנייה…', logNoBuild:'אין בנייה עדיין בפרויקט הזה.',
    logGameReturn:'המשחק כבר עבר את כל הבדיקות. עכשיו משפרים משהו שנראה לא נכון בתמונות שלו. עצירה עכשיו מוותרת על המשחק שכבר מוכן.',
    logResumed:'הבנייה נקטעה באמצע. ממשיכים מהנקודה האחרונה שנשמרה, בלי להתחיל מחדש.', logRestarted:'הבנייה נתקעה אצלנו באמצע. מתחילים מחדש מהתחלה.',
    checkingApproval:'מאמתים אישור ותקציב — הבנייה עדיין לא התחילה.',
    uiEmpty:'האתר שנבנה יצא ריק', uiMissing:{form:'טופס', input:'שדות קלט', button:'כפתור', table:'טבלה', content:'תוכן'}, uiMissingLead:'חסרים בו', uiEmptyTail:'אז לא מסרנו אותו.',
    errCodes:{game_question:'יש לנו שאלה לפני שמוסיפים למשחק.',game_addition:'לא הצלחנו להוסיף למשחק את מה שביקשתם.',preview_no_build_queue:'בגרסת הבדיקה הזו של 148AI אי אפשר לבנות, ולכן הבנייה לא התחילה.', build_not_found:'הבנייה לא התחילה בגלל תקלה אצלנו.', verification_failed:'לא הצלחנו לבנות את האתר הפעם.',
      needs_customer_input:'חסר פרט שרק אתם יכולים לתת, ולכן עצרנו את הבנייה. לא נמציא אותו.',
      release_policy_failed:'בנינו את האתר, אבל הוא לא עבר את הבדיקות שלנו, אז לא מסרנו אותו.',
      quality_gate_failed:'האתר נבנה אבל לא יצא מספיק טוב, אז לא מסרנו אותו.',
      preview_not_ready:'בנינו את האתר, אבל הוא לא נפתח כשניסינו אותו, אז לא מסרנו אותו.',
      security_gate_failed:'מצאנו באתר שנבנה בעיה שעלולה לסכן את המידע של המבקרים בו, אז לא מסרנו אותו.',
      rights_gate_not_clear:'האתר נבנה ונשמר, אבל לא הצלחנו לוודא שמותר להשתמש בכל מה שיש בו (למשל תמונה או שם), ולכן הוא עוד לא מוכן.',
      unsupported_dependency:'האתר שביקשתם צריך משהו שאנחנו עוד לא יודעים לבנות.',
      worker_lost:'הבנייה נתקעה ועצרנו אותה.',
      result_not_saved:'השינוי הוכן אבל לא הצלחנו לשמור אותו, ולכן לא שינינו כלום. נסו שוב בעוד כמה דקות.',
      checkpoint_unusable:'הבנייה נקטעה באמצע, ולא הצלחנו לוודא שמה שכבר נבנה נשמר כמו שצריך, אז עצרנו במקום להמשיך ממנו.',
      build_timeout:'הבנייה נמשכה יותר מדי זמן ועצרנו אותה לפני שהסתיימה.',
      provider_liability_unknown:'הבנייה נעצרה באמצע. עוד לא ידוע אם חויבתם על מה שכבר נעשה.',
      worker_exception:'משהו השתבש אצלנו בזמן הבנייה. זה לא בגללכם.',
      model_budget_exhausted:'הבקשה גדולה מדי לבנייה אחת, והבנייה נעצרה לפני שהסתיימה.',
      model_unavailable:'יש עומס אצלנו כרגע, והבנייה לא הושלמה. כדאי לחכות כמה דקות.',
      page_design_budget:'עיצוב העמודים הגיע לתקרת ההוצאה שלו לבנייה אחת, ולכן הבנייה נעצרה לפני שהסתיימה.',
      page_design_calls:'עיצוב העמודים השתמש בכל הצעדים שמותרים לו בבנייה אחת, ולכן הבנייה נעצרה לפני שהסתיימה.',
      site_content_invalid:'לא הצלחנו להכין תוכן תקין לאתר גם לאחר תיקון. הבנייה לא הושלמה, ואפשר לנסות שוב.',
      site_render_defect:'התוכן הוכן, אבל תקלה אצלנו מנעה הצגה תקינה של האתר. הוא לא סומן כמוכן. אפשר לנסות שוב.',
      model_bad_output:'קיבלנו תשובות, אבל אף אחת לא הייתה בפורמט הדרוש לבנייה. עצרנו לפני הבדיקות. זו לא בעיה של עומס או מגבלת שימוש. אפשר לנסות שוב.',
      model_game_rejected:'הבנייה נעצרה: המשחק שנכתב לא עמד בבדיקות שלנו גם אחרי כמה ניסיונות תיקון, ולכן לא מסרנו אותו. זו תקלה אצלנו. אפשר לנסות שוב.',
      model_output_exhausted:'התשובה נגמרה בלי תוכן: הגענו למגבלת האורך של התשובה לפני שנכתב משהו מהאתר. עצרנו לפני הבדיקות. זו לא בעיה של עומס או מגבלת שימוש.',
      attempt_ledger_unavailable:'לא הצלחנו לרשום את עלויות הבנייה, ולכן עצרנו לפני שהתחלנו ליצור את האתר. אפשר לנסות שוב בעוד כמה דקות.',
      plan_violation:'הבנייה נעצרה: אחד השלבים חרג מהתוכנית שאושרה לבנייה הזאת. הפירוט בפרטים הטכניים.',
      infrastructure_not_configured:'אחד הכלים הדרושים לבנייה לא היה מוכן אצלנו, ולכן לא התחלנו לבנות. זו תקלה אצלנו. אפשר לנסות שוב.',
      capability_not_configured:'אחת היכולות שהאתר צריך, למשל יצירת תמונות, עדיין לא הייתה מוכנה אצלנו. הבנייה נעצרה לפני היצירה.',
      release_policy_unavailable:'הבנייה הסתיימה, אבל דוח האיכות שנדרש כדי לסמן אותה כמוכנה לא נוצר, ולכן היא לא סומנה כמוכנה. הפירוט בפרטים הטכניים.',
      provider_quota_exhausted:'יש עומס אצלנו כרגע, והבנייה לא הושלמה. כדאי לחכות כמה דקות.',
      model_policy_blocked:'משהו השתבש אצלנו בזמן הבנייה. זה לא בגללכם.',
      capability_gate_failed:'חלק מהאתר (למשל התמונות) לא הצלחנו להכין, אז לא מסרנו אותו.',
      image_mismatch:'התמונה שנוצרה לא מראה את מה שביקשתם, ולכן עצרנו את הבנייה.',
      image_not_described:'כדי להכין תמונה היינו צריכים לדעת מה היא מראה, וזה לא היה ברור בבקשה, אז עצרנו לפני שבנינו. כתבו מה התמונה צריכה להראות (למשל ״תמונה של כל יעד״) ונמשיך.'},
    // Plain words (owner 2026-11-21): a failed build is said in the customer's terms -- what happened, what happened to their
    // money (only when the record says so), and ONE action that exists. An unknown failure code gets failUnknown, never the
    // raw text. serverSaid: the server's own English sentences (409/422), answered by their code.
    failUnknown:'הבנייה לא הצליחה בגלל תקלה אצלנו.', failNotCharged:'לא חויבתם.', failWrittenAnew:'המשחק שכתבנו נכשל שוב ושוב, ולכן בניסיון הבא נכתוב אותו מחדש.',
    failNext:{ retry:l=>`אפשר לנסות שוב: לחצו על "${l}".`, edit:l=>`אפשר לשנות את הבקשה ולנסות שוב: לחצו על "${l}".`, input:l=>`כתבו את הפרט החסר בבקשה: לחצו על "${l}".` },
    failMissing:{ phone:'מספר הטלפון', hours:'שעות הפתיחה' },
    ownerTech:'פרטים טכניים (מוצגים רק לחשבון הבעלים)',
    serverSaid:{ build_contract_invalid:'התוכנית הזו כבר לא בתוקף. טענו את הדף מחדש ואשרו שוב.',
      empty_message:'ההודעה ריקה. כתבו משהו, בחרו תשובה או צרפו תמונה.',
      idempotency_conflict:'הבקשה הזו כבר נשלחה פעם עם פרטים אחרים. טענו את הדף מחדש ונסו שוב.',
      approval_required:'קודם צריך לאשר שהבנתי נכון את הבקשה: לחצו בשיחה על "כן, זה נכון", ואז נסו שוב.' },
    // warehouse 142: the 409 codes of the approval and the plan, in words; the server's English sentence (and any id in it) stays in the log
    conflictSaid:{ approval_not_found:"לא מצאנו אישור לבקשה הזו. אשרו את הבקשה בשיחה ונסו שוב.", approval_used:"האישור הזה כבר שימש להתחלת בנייה. כדי לבנות שוב, אשרו את הבקשה מחדש.", approval_stale:"האישור כבר לא תקף, כי משהו בבקשה או במחיר השתנה מאז. אשרו את הבקשה כמו שהיא עכשיו.", approval_expired:"האישור פג. אשרו את הבקשה שוב כדי להמשיך.", brief_incomplete:"עוד חסרים פרטים בבקשה. ענו על השאלות הפתוחות בשיחה ואז נסו שוב.", requirements_invalid:"משהו בבקשה לא ברור מספיק כדי לבנות ממנו. כתבו בשיחה מה חסר, או שנו את הבקשה." },
    techDetails:'פרטים טכניים', previewStarting:'מפעילים תצוגה מקדימה…', previewRunning:'התצוגה המקדימה פועלת.',
    previewNotPreviewable:'הגרסה הזאת לא ניתנת להצגה מקדימה: ', previewUnavailable:'התצוגה המקדימה לא זמינה כרגע: ',
    previewFailed:'התצוגה המקדימה נכשלה: ', previewExpired:'התצוגה המקדימה פגה. אפשר להפעיל אותה מחדש.',
    startPreview:'הפעלת תצוגה מקדימה',
    duplicateBuild:'התוכנית הזאת כבר נבנית או נבנתה — מוצגת הבנייה הקיימת. כדי לבנות שוב, עדכנו את הבקשה.',
    current:'נוכחית', restore:'שחזור לגרסה הזו', restored:'שוחזר. נוצרה גרסה חדשה.', noVersions:'עדיין אין גרסאות.',
    modQueued:'השינוי נשלח. בונים גרסה מועמדת ובודקים אותה…', modReview:'הגרסה המועמדת עברה את הבדיקות. מה תרצו לעשות?',
    accept:'אישור השינוי', reject:'דחייה', modAccepted:'השינוי אושר ונשמר כגרסה חדשה.', modRejected:'השינוי נדחה.',
    modAsks:'שאלה לפני שממשיכים: ',modAskedAbout:'ביקשתם: ',modAnswerHint:(send)=>'כתבו את התשובה ולחצו "'+send+'". מה שביקשתם נשמר.',
    modFailed:'השינוי נכשל: ', modFailNext:{ retry:l=>`אפשר לנסות שוב: כתבו את השינוי ולחצו על "${l}".`, edit:l=>`כדאי לנסח את הבקשה אחרת: שנו את הניסוח ולחצו על "${l}".` },
    // Warehouse 70 (review of #574): a failed CHANGE has its own words. The site the customer has stays as it was and
    // nothing of the change is saved (the candidate is stored only when it is ready for review), so no build sentence
    // that says "the site was built / saved" is reused here.
    modStayed:'האתר נשאר כמו שהיה, ושום דבר מהשינוי לא נשמר.', modStayedBought:'המשחק נשאר כמו שהיה. מה שנקנה רשום כאן:', modPlanReview:'זו הצעה: עדיין לא נבנה ולא נבדק דבר, ולא נקנה דבר. לאשר ולהתחיל?',
    modPlanAgain:'זו הערכה חדשה לאותה תוכנית: שום דבר נוסף לא נקנה עדיין. לאשר ולהמשיך?', modAgain:'לנסות שוב עם אותה תוכנית', modAgainHint:'קודם תקבלו הערכה חדשה: מה כבר נקנה ומה נשאר לשלם. שום דבר לא נקנה לפני שתאשרו. בקשה חדשה במקום זה עלולה לקנות שוב.', modFailUnknown:'השינוי לא הצליח בגלל תקלה אצלנו.',
    modNeedsClarity:l=>`לא הבנו מה בדיוק לשנות, ולכן לא שינינו כלום. כתבו את השינוי שוב עם פרט נוסף (מה לשנות ואיפה) ולחצו על "${l}".`,
    modConflict:l=>`האתר השתנה בזמן שהכנו את השינוי, ולכן לא החלנו אותו. כתבו את השינוי שוב ולחצו על "${l}".`,
    modErrCodes:{game_question:'יש לנו שאלה לפני שמוסיפים למשחק.',game_addition:'לא הצלחנו להוסיף למשחק את מה שביקשתם.',verification_failed:'לא הצלחנו להכין את השינוי הזה: הגרסה החדשה לא עברה את הבדיקות שלנו.',
      quality_gate_failed:'השינוי הוכן, אבל האתר לא יצא איתו מספיק טוב, אז לא מסרנו אותו.',
      security_gate_failed:'מצאנו בגרסה החדשה בעיה שעלולה לסכן את המידע של המבקרים באתר, אז לא מסרנו אותה.',
      rights_gate_not_clear:'לא הצלחנו לוודא שמותר להשתמש בכל מה שהשינוי מוסיף (למשל תמונה או שם), ולכן לא מסרנו אותו.',
      no_change_produced:'התיקון רץ, אבל לא יצא ממנו שום הבדל באתר, ולכן אין מה לאשר.',
      'worker_lost':'הטיפול בשינוי נתקע ועצרנו אותו.',
      'provider_liability_unknown':'הטיפול בשינוי נעצר באמצע. עוד לא ידוע אם חויבתם על מה שכבר נעשה.',
      'build_timeout':'הטיפול בשינוי לקח יותר מדי זמן ועצרנו אותו לפני שהסתיים.',
      worker_exception:'משהו השתבש אצלנו בזמן הטיפול בשינוי. זה לא בגללכם.',
      result_not_saved:'השינוי הוכן, אבל לא הצלחנו לשמור אותו.',
      model_unavailable:'יש עומס גדול אצלנו כרגע, והשינוי לא הושלם. כדאי לחכות כמה דקות.',
      model_bad_output:'קיבלנו תשובות, אבל אף אחת לא הייתה בפורמט שדרוש כדי להכין את השינוי, ולכן עצרנו לפני הבדיקות. זו לא בעיה של עומס או מגבלת שימוש.',
      model_game_rejected:'השינוי נעצר: המשחק שנכתב לא עמד בבדיקות שלנו גם אחרי כמה ניסיונות תיקון, ולכן לא שינינו כלום. אפשר לנסות שוב.',
      model_output_exhausted:'התשובה נגמרה בלי תוכן: הגענו למגבלת האורך של התשובה לפני שנכתב משהו מהשינוי. עצרנו לפני הבדיקות. זו לא בעיה של עומס או מגבלת שימוש.',
      model_budget_exhausted:'השינוי גדול מדי בשביל פעם אחת, והטיפול בו נעצר לפני שהסתיים.',
      attempt_ledger_unavailable:'לא הצלחנו לתעד את עלות הטיפול בשינוי, ולכן עצרנו לפני שהתחלנו. אפשר לנסות שוב בעוד כמה דקות.',
      plan_violation:'הטיפול בשינוי נעצר: אחד מהשלבים יצא מהגבולות שנקבעו לו.',
      checkpoint_unusable:'הטיפול בשינוי נקטע באמצע, ולא הצלחנו לוודא שמה שכבר נעשה נשמר כמו שצריך, ולכן עצרנו במקום להמשיך ממנו.'},
    classification:'סיווג',
    gateNames:{verification:'אימות', quality:'איכות', security:'אבטחה', rights:'זכויות'},
    checksNotRun:'בדיקות שלא רצו', checksNoneRan:'אף בדיקה לא רצה: הבנייה נעצרה לפני הבדיקות.',
    checkNames:{click_through_actions:'בדיקת לחיצה על כל כפתור וקישור',preview_starts:'הפעלת ניסיון', behavioural_acceptance:'בדיקת התנהגות', browser_flow:'בדיקת דפדפן', visual_layout_desktop_mobile:'מראה הדף במחשב ובטלפון', rtl_verification:'כיוון הכתיבה בעברית ובערבית', qa_review:'סקירת איכות', qa_review_blocking_findings:'ממצאי סקירת האיכות', reviewer_independent_of_author:'סוקר שאינו הכותב', sandbox_build_and_tests:'בדיקות הקוד', cross_file_consistency:'עקביות בין הקבצים', dependency_allowlist:'ספריות מאושרות', approved_criteria_covered:'כיסוי הדרישות שאושרו', approved_criteria_outside_http:'השפה והמראה שאישרתם', quality_score:'ציון איכות', static_security_scan:'סריקת אבטחה', rights_clear:'זכויות', acceptance_criteria_defined:'הגדרת דרישות קבלה', verification_chain_passed:'מעבר כל שלבי הבדיקה'},
    repairStopped:'התיקון האוטומטי נעצר',
    repairStops:{not_verified:'הבנייה לא אומתה: לא הצלחנו לבדוק את העובדות שבעמוד מול מה שכתבתם, ולכן הוא לא נמסר. לא נמצא בו פגם.', resumed_check_not_run:'הבנייה נקטעה והמשיכה, אבל אחת הבדיקות לא רצה, ולכן המוצר לא נמסר. לא נמצא בו פגם חדש.', resumed_not_repairable:'הבנייה נקטעה והמשיכה, ובבדיקה החוזרת נמצאה בעיה. אי אפשר לתקן אוטומטית אחרי הפסקה כזו, וצריך לבנות מחדש.', design_cost_ceiling:'התיקון האוטומטי נעצר: עיצוב העמודים הגיע לתקרת ההוצאה שלו לבנייה אחת.', design_call_ceiling:'התיקון האוטומטי נעצר: עיצוב העמודים הגיע למספר הקריאות המרבי שלו לבנייה אחת.', time_budget:'התיקון האוטומטי נעצר: הבנייה הגיעה למגבלת הזמן שלה, ולכן לא התחיל סבב תיקון נוסף.', no_progress_repository_unchanged:'התיקון האוטומטי נעצר: סבב התיקון האחרון לא שינה שום קובץ, ולכן סבב נוסף לא היה משנה דבר.', no_progress_repository_cycle:'התיקון האוטומטי נעצר: התיקון חזר לגרסה שכבר נבדקה ונכשלה.', no_progress_empty_patch:'התיקון האוטומטי נעצר: סבב התיקון לא הציע שום שינוי.', no_progress_same_failure:'התיקון האוטומטי נעצר: סבב התיקון נגמר באותו כשל בדיוק כמו הסבב שלפניו.', max_repair_rounds:'התיקון האוטומטי נעצר: נגמרו סבבי התיקון שהוקצו לבנייה הזאת.', needs_customer_input:'התיקון האוטומטי נעצר: חסר פרט שרק אתם יכולים לתת.', test_value_fixed_twice:'התיקון האוטומטי נעצר: אותו ערך צפוי בבדיקה תוקן פעמיים, ולכן הבנייה הועברה לבדיקה ידנית.', test_edit_refused:'התיקון האוטומטי נעצר: התיקון ניסה לשנות בדיקה בדרך שאינה מותרת, והשינוי בוטל, ולכן הבנייה הועברה לבדיקה ידנית.', plan_edit_refused:'התיקון האוטומטי נעצר: פעמיים השינוי היחיד של התיקון היה החלשה של תוכנית הבדיקה של המוצר במקום תיקון הקוד, והשינוי בוטל בשתי הפעמים.', repair_model_unavailable:'התיקון האוטומטי נעצר: אף מודל לא החזיר תיקון תקין (תשובה שאינה בפורמט, תשובה שנקטעה, או ספק בלי יתרה). הבנייה הסתיימה על הגרסה הטובה ביותר, עם תוצאות הבדיקות שלמטה. לא חויבתם.'},
    gates:'בדיקות', usage:'שירותים חיצוניים', costActual:'עלות בפועל', costBasis:'בסיס העלות', warnings:'אזהרות',
    requestIds:'מזהי בקשות', tokens:'טוקנים (קלט/פלט)', none:'אין',
    backendMissing:'<b>הבנייה לא זמינה כרגע.</b> זה אצלנו, לא אצלכם. אפשר להירשם, לנהל פרויקטים ולראות תוכנית ועלות.',
    emailUnverified:'האימייל עדיין לא אומת.',
    err401:'פג תוקף ההתחברות. היכנסו שוב.',
 errBadCreds:'האימייל או הסיסמה שגויים. אם אין לך חשבון — לחצו "יצירת חשבון חינם".',
 errAccountExists:'החשבון הזה כבר קיים. עברו ל"כניסה" עם אותה סיסמה.', err402:'אין מספיק יתרה לבנייה הזו: ', tryAgain:'נסו שוב',
    errPlanNotIncluded:'הבנייה הזו גדולה ממה שכלול אצלכם. אפשר לבקש פחות דברים, ואז היא תיכנס.', errAllowanceExhausted:'נגמרה היתרה. אפשר לבנות אתר קטן יותר.',
    err403:'אין הרשאה לפעולה הזו.', err404:'לא נמצא.', err409:'צריך הבהרה לפני שממשיכים.',
    err503:'השירות הזה עוד לא זמין: ', errNet:'אין חיבור אלינו. בדקו את החיבור לאינטרנט ונסו שוב.', errTimeout:'לא קיבלנו תשובה תוך 2 דקות. הפעולה אולי עוד רצה — רעננו בעוד רגע לפני שתנסו שוב.',
    err5xx:'משהו נכשל אצלנו. נסו שוב בעוד רגע; אם זה חוזר, שלחו צילום מסך.', offline:'אין חיבור לאינטרנט. מה שמוצג עשוי להיות לא מעודכן; הפעולות יחזרו לעבוד כשהחיבור יחזור.',
    err429:'יותר מדי בקשות בזמן קצר, אז עצרנו לרגע כדי לשמור על החשבון. נסו שוב בעוד כמה דקות.',
    dataPersistent:'הנתונים שתזינו באפליקציה נשמרים גם אחרי הפעלה מחדש ובגרסה הבאה (אין עדיין גיבוי).',
    shareLabel:'מי יכול לפתוח', sharePRIVATE:'רק אני (פרטי)', shareSHARED:'כל מי שיש לו קישור שיתוף', sharePUBLIC:'כולם (ציבורי)', shareLink:'קישור שיתוף', dataTemporary:'נתונים זמניים: מה שתזינו יימחק כשהתצוגה תיעצר.',
    needPrompt:'כתבו לפחות כמה מילים על האפליקציה.', needEmail:'הזינו אימייל וסיסמה של 10 תווים לפחות.',
    registered:'החשבון נוצר.', created:'הפרויקט נוצר.', renamed:'השם נשמר.', archived:'הפרויקט הועבר לארכיון.',
    downloadReady:'ההורדה התחילה.', untitled:'פרויקט חדש',
    lifecycle:'מחזור בנייה מלא: תכנון, קוד, התקנה, בנייה, בדיקות, תיקונים, תצוגה וייצוא', operatorDetails:'פרטים לצוות שלנו',
    b_durable_backend_not_configured:'הבנייה לא זמינה כרגע. זה אצלנו, לא אצלכם.',
    b_infrastructure:k=>`חלק מהאפליקציה עוד לא מוכן: ${k}`, b_image_provider:'יצירת אייקון ותמונות לא מוגדרת.',
    b_plan_cannot_authorize_cost:'הבנייה הזו גדולה ממה שכלול אצלכם.',
    mediaTitle:'מדיה שתיווצר בבנייה', mediaKinds:{'hero/brand visual':'תמונה ראשית', 'product icon':'אייקון', 'media.image.generate':'תמונה', 'media.video.generate':'וידאו', 'media.audio.tts':'הקראה קולית', 'media.audio.music':'מוזיקה'}, mediaOptional:'אופציונלי',
    planReasons:{'cost class not included in plan':'בנייה בגודל הזה לא כלולה אצלכם.', 'monthly credits exhausted':'נגמר מה שכלול אצלכם החודש.', 'paid-provider budget exhausted':'סכום הבנייה של החודש נגמר.'},
    b_qa_budget_denied:'תקציב אב־הטיפוס אינו מאפשר את הבנייה הזו. בדקו את יתרת בדיקות הפיתוח או נסו בקשה מצומצמת יותר.',
    qaBudgetTitle:'תקציב בדיקות אב־טיפוס — פרטי', qaBudgetRemaining:'יתרה פנימית מוערכת',
    qaBudgetLimit:'מגבלת הרשאה לבנייה אחת', qaBudgetActual:'אלה רישומי העלות של 148AI; לא יתרות אצל ספקי ה־AI.',
    b_cost_quote_unknown:'לחלק ממה שביקשתם עוד אין מחיר, ולכן אי אפשר להתחיל לבנות.',
    b_cost_quote_unavailable:'לא התקבלה הצעת מחיר מאומתת לבנייה.',
    b_spec_not_approved:'לפני שמתחילים לבנות, צריך לאשר שהבנתי נכון את הבקשה: לחצו על "כן, זה נכון".',
    b_plan_not_verified:'התוכנית עוד לא מוכנה. אשרו שהבנתי נכון את הבקשה ואכין אותה: לחצו על "כן, זה נכון".',
    b_approval_state_unavailable:'כרגע אי אפשר לבדוק אם אישרתם את הבקשה, ולכן לא מתחילים לבנות. זה אצלנו, לא אצלכם. נסו שוב בעוד כמה דקות.',
    b_brief_stale:'הבקשה השתנתה מאז שאישרתם אותה. אשרו את הבקשה כמו שהיא עכשיו: לחצו על "כן, זה נכון".',
    readinessBuilt:'הבנייה האחרונה הסתיימה בהצלחה', readinessNextBlocked:'בנייה נוספת לא אפשרית כרגע',     readinessReady:'ניתן לבקש אישור בנייה', readinessBlocked:'לא ניתן להתחיל בבנייה כרגע', readinessUnknown:'מוכנות הפרויקט טרם נבדקה', readinessRunning:'בניית הפרויקט מתבצעת', readinessDetails:'לפרטים',
    readinessBlockedHelp:l=>`עוד אי אפשר להתחיל לבנות, ואין לנו כרגע הסבר מדויק למה. אפשר לשנות את הבקשה ולנסות שוב: לחצו על "${l}".`,
    quoteMissingTitle:'מה שעוד אין לו מחיר:', quoteMissingHelp:l=>`אם אפשר לוותר על זה, הורידו את זה מהבקשה ונבנה בלי זה: לחצו על "${l}".`, quoteUnverified:'לחלק ממה שביקשתם עוד אין לנו מחיר, ולכן אי אפשר להתחיל לבנות.', unknownBlocker:'נדרש בירור נוסף לפני התחלת הבנייה.',
    k_database:'שמירת מידע', k_auth_session:'התחברות וסשנים', k_object_storage:'אחסון קבצים', k_scheduled_http:'משימות מתוזמנות', k_outbound:'מיילים ו-webhooks',
    newChat:'שיחה חדשה · פרויקט חדש', searchProjects:'חיפוש פרויקטים', canBuildTitle:'מה אפשר לבנות היום', noMatches:'לא נמצאו פרויקטים',
    hideSidebar:'הסתרת הסרגל', showSidebar:'הצגת הסרגל', previewToggle:'תצוגה', expandPreview:'הגדלת התצוגה', shrinkPreview:'הקטנת התצוגה',
    hidePreview:'סגירת התצוגה', resizePreview:'גרירה לשינוי רוחב התצוגה', send:'שליחה',
    charsLeft:n=>`נשארו ${n} תווים בהודעה הזאת`,
    charsAtLimit:n=>`ההודעה הגיעה למקסימום של ${n} תווים, ולא ייכנס בה עוד טקסט. אפשר לשלוח את ההמשך בהודעה נוספת.`,
    loadEarlier:'טעינת הודעות קודמות', loadingEarlier:'טוענים הודעות קודמות…',
    tokensNotMeasured:'לא נמדד במלואו',
    iconFromUploadedLogo:'האייקון של האתר (לדפדפן ולאפליקציה) ייווצר מהלוגו שהעליתם.', iconFromBrandLogo:'האייקון של האתר ייווצר מהלוגו של העסק. הלוגו עוד לא מוכן, ולכן האייקון יחכה ללוגו.',
    logoLeftOutPre:'לא הצלחנו להכין לוגו שמתאים ל', logoLeftOutPost:', ולכן בנינו את האתר בלעדיו. אפשר לבקש אותו שוב בבנייה חדשה.',
    imagesLeftOut:'תמונות שהושארו בחוץ', imageGameArtPre:'לא הוספנו תמונה נפרדת ל', imageGameArtPost:' כי אמנות המשחק נוצרת בצנרת המשחק.', imageGameCodePost:' כי המשחק נצבע בקוד.', imageOverCapPre:'לא הוספנו תמונה ל', imageOverCapPost:' כי הגענו לתקרה של 50 תמונות באתר.', imageUnjudgeablePre:'לא יצרנו תמונה ל', imageUnjudgeablePost:' כי אי אפשר לוודא שהיא מתאימה לנושא; אפשר לנסח את הנושא בצורה ברורה יותר בבנייה חדשה.',
    imageLeftOutPre:'לא הצלחנו להכין תמונה שמתאימה ל', imageLeftOutPost:', ולכן בנינו את האתר בלעדיה. אפשר לבקש אותה שוב בבנייה חדשה.',
    legalQuestions:'שאלות לעורך הדין שלך (לא נבדקו מול שום חוק)',
    chatPlaceholder:'כתבו מה תרצו לבנות או לשנות…', you:'אתם', assistant:'148AI', language:'שפה', docTitle:'148AI · סביבת יצירה',
    tab_req:'דרישות', tab_plan:'תוכנית ועלות', tab_build:'בנייה', tab_change:'שינוי', tab_versions:'גרסאות', tab_details:'פרטים', tab_built:'המוצר',
    actShowPlan:'הצגת הסיכום, התוכנית והעלות', actApprove:'לאשר ולהתחיל לבנות', actApproveSpec:'כן, זה נכון',
    windowsTitle:'חלונות באתר', windowsHint:'סמנו כל חלון שתרצו באתר. חלון שלא מסומן לא ייבנה.',
    canonAck:'אני מאשר/ת בנייה בלי הפרטים החסרים שלמעלה (הם לא יומצאו, והחלק שתלוי בהם יושמט)', actConfirmMod:'שליחת השינוי לביצוע',
    delegateShort:'בחרו עבורי', convNotReady:'השיחה החכמה עוד לא זמינה כאן. השאלות המודרכות עובדות כרגיל.', fallbackNote:'השיחה החכמה עוד לא זמינה כאן, אז עברתי לשאלות המודרכות. הן מופיעות במסך "דרישות" ונשמרות.', archTitle:'תוכנית העבודה (מחלקות ומשימות)', feasibility:'היתכנות', layer:'שלב',
    f_FEASIBLE:'יש היתכנות טכנית', f_FEASIBLE_WITH_CONSTRAINTS:'היתכנות טכנית עם מגבלות', f_BLOCKED:'חסום כרגע', f_UNSUPPORTED:'לא נתמך עדיין', f_UNKNOWN:'לא ידוע',
    constraints:'מגבלות', ifNeeded:'אם צריך', tasksTitle:'פרטים טכניים: מי עושה מה', buildRunning:'הבנייה רצה', phaseQueued:'ממתינה בתור', phaseRecovering:'חוזרת לתור אחרי תקלה', phaseCancelled:'בוטלה', interpreterNote:'הפירוש נעשה בכללים קבועים (ללא מודל AI)',
    ts_SUCCEEDED:'הושלם', ts_RUNNING:'רץ', ts_PENDING:'ממתין', ts_READY:'מוכן', ts_FAILED:'נכשל', ts_BLOCKED:'חסום', ts_CANCELLED:'לא בוצע', ts_REPAIRING:'בתיקון', ts_NOT_RECORDED:'לא נרשם',
  },
  en: {
    skip:'Skip to content', projects:'Projects', manage:'Manage', logout:'Sign out',
    hero:'Describe your web app.', lead:'148AI plans, builds, tests and previews it.',
    how1:'Write what the app should do and for whom.', how2:'Get a plan and a maximum cost, then approve it.',
    how3:'Watch the build, try it in a preview, ask for changes and download the code.',
    signinTitle:'Sign in', email:'Email', password:'Password', passwordHint:'At least 10 characters.', showPassword:'Show password', hidePassword:'Hide password',
    login:'Sign in', register:'Create free account',
    firstProject:'Your first project', projectName:'Project name', createProject:'Create project',
    request:'What do you want to build?', build:'Continue', planHint:'Nothing is built or charged before you approve a summary and a cost.',
    expandWriting:'Expand the writing area', collapseWriting:'Return to the compact writing area', writingDialog:'Long request editor',
    modeLegend:'How would you like to continue?', modeGuided:'Guided discovery', modeGuidedHint:'A few short questions — colours, font and style too. "No preference" is always an option.',
    modeRecommend:'Let 148AI recommend and choose', modeRecommendHint:'We choose from what you wrote; you review everything in the summary before approving.',
    discTitle:'Let\'s get the request right', discProgress:(a, r) => `${a} decisions · ${r} left`, why:'Why we ask: ',
    delegate:'No preference — choose for me', delegateWill:v => `(will use: ${v})`, suggestedFromRequest:'(from your request)',
    next:'Continue', skipGroup:'Skip these questions', pauseNote:'Everything is saved. You can continue after a refresh or from another device.',
    decided:'Decided so far', change:'Change', save:'Save', cancel:'Cancel', needAnswer:q => `Please answer: ${q}`,
    discDone:'Discovery is complete. Here is the summary — check it before approving.', showSummary:'Show summary and cost',
    src_message:'from your request', src_answer:'your answer', src_delegated:'chosen for you', src_default:'default',
    sumGoal:'Goal', sumIncluded:'Included', sumExcluded:'Not included for now', semanticTitle:'How we understood your request', semanticIncluded:'Required in the product', semanticExcluded:'Not requested', semanticUncertain:'Needs clarification', sumAssumptions:'Chosen for you (you can change these)',
    updateRequest:'Update the request', approveBuild:'Approve and start building', approvalExpired:'The approval expired. Review the summary and approve again.',
    builtTitle:'What has been built', newBuild:'New product in a new project', newProjectPlus:'+ New project', newProjectHint:'Each product gets its own project. Name it, then describe what to build.', nameRequired:'Give the project a name.', builtVersion:'Current version', files:'files',
    progress:'Build progress', modifyTitle:'What would you like to change?', modifySend:'Send change', versions:'Versions',
    evidence:'Technical details and evidence', refresh:'Refresh', openTab:'Open in new tab',
    noPreview:'Your app appears here once the build finishes.', download:'Download source (ZIP)', publish:'Publish',
    publishNotConfigured:'Publishing is not configured on this server yet. You can download the code and test it in the preview.',
    manageProject:'Manage project', rename:'Rename', saveName:'Save name', archive:'Archive',
    newProject:'New project', close:'Close',
    promptPlaceholder:'For example: an appointment system for a barbershop, with a calendar for barbers, self-booking for customers and email reminders.',
    propTitle:'Your proposal', propLooks:'This is how it will look', propGeneric:'General suggestion', propEstimate:'estimate', propPrice:'Build price', propIncluded:'Included', propExcluded:'Not included', propFacts:'Your details, as you wrote them', propApprove:'Approve and start building', propChange:'Change something', propEdit:'Change', propUp:'Move up', propDown:'Move down', propRemove:'Remove', propSave:'Save', propUndo:'Undo the last change', propApproving:'Approving and starting the build…', propNotYet:'The proposal is not ready yet: we will complete the details in the conversation.',
    planTitle:'The plan', understood:'What we understood', roles:'Users', data:'Data', integrations:'Integrations',
    capabilities:'Capabilities the build needs', infrastructure:'App infrastructure', cost:'Cost',
    dismissBtn:'I did not ask for this', dismissedTitle:'You removed from the plan', dismissRestore:'Bring back', dismissSaving:'Updating the plan…',
    dismissStillNeeded:'This cannot be removed: something else in the plan needs it.', dismissFailed:'We could not remove it. Try again.',
    dismissRemoved:n=>`Removed from the plan: ${n}. The price is updated.`, dismissRestored:n=>`Brought back to the plan: ${n}. The price is updated.`,
    dismissApproveAgain:' To start building, approve the plan again: the button below.', dismissReady:' You can start building.', dismissStillBlocked:' The plan is still blocked: ',
    estimated:'Estimate', maximum:'Approved maximum', questions:'Questions before we start', blockersTitle:'What is blocking right now',
    creditsRequired:'Price of this build (taken from your balance)', creditsRemaining:'Your balance', quoteStatus:'The price',
    confirm:'Approve and start building', editRequest:'Edit request', costUnknown:'Cannot be calculated',
    byPipeline:'in the build', byProvider:'external provider', required:'required', optional:'optional',
    st_LIVE:'Live', st_PARTIAL:'Configured, not verified', st_NOT_CONFIGURED:'Not configured', st_BLOCKED:'Blocked',
    st_SELF_CONTAINED:'Built into the app', st_PRICED:'Authorized', st_UNKNOWN:'No price yet', st_NOT_AUTHORIZED:'Not authorized',
    stepPlanning:'Planning', stepContract:'Build contract', stepInfra:'Infrastructure', stepAssets:'Assets (icon and images)',
    stepGenerate:'Generating code, building, testing and repairing', stepGates:'Quality, security and rights gates', stepPreview:'Preview',
    noteGenerate:'Build, tests and repairs run as one step. The number of repair rounds is reported at the end.',
    repairs:n=>`Repair rounds: ${n}`, queued:'Waiting in queue', queuedNext:'Waiting in queue: your build is next', queuedAhead:n=>`Waiting in queue: ${n === 1 ? '1 job' : n + ' jobs'} ahead of your build`, started:'Build started', buildReady:'Build finished successfully.',
    buildFailed:'Build failed',
    openDraftPreview:'Open the draft in Preview (did not pass every check)',
    stopBuild:'Stop the build', stopChange:'Stop the change', stopChangeConfirm:'Stop the change? Only what was already used is charged.', modCancelled:'The change was stopped.', stopConfirm:'Stop the build? Only what was already used is charged, and no version is created.',
    stopping:'The build stops when the current step ends. That is usually a few minutes, but one long model step can take up to an hour.', buildCancelled:'The build was stopped. Only what was already used is charged.',
    liveLog:'What is happening now', logEmpty:'Waiting for the build server…', logNoBuild:'No build in this project yet.',
    logGameReturn:'The game already passed every check. We are now improving something that looks wrong in its pictures. Stopping now gives up the finished game.',
    logResumed:'The build was cut off part-way. We are continuing from the last saved point, without starting over.', logRestarted:'The build got stuck on our side. Starting again from the beginning.',
    checkingApproval:'Checking approval and budget — no build has started yet.',
    uiEmpty:'The site that was built came out empty', uiMissing:{form:'a form', input:'input fields', button:'a button', table:'a table', content:'content'}, uiMissingLead:'missing', uiEmptyTail:'so we did not hand it over.',
    errCodes:{game_question:'We have a question before adding to the game.',game_addition:'We could not add what you asked to the game.',preview_no_build_queue:'This test version of 148AI cannot build, so the build did not start.', build_not_found:'The build did not start because of a problem on our side.', verification_failed:'We could not build the site this time.',
      needs_customer_input:'A detail only you can give is missing, so we stopped the build. We will not invent it.',
      release_policy_failed:'We built the site, but it did not pass our checks, so we did not hand it over.',
      quality_gate_failed:'The site was built but did not come out good enough, so we did not hand it over.',
      preview_not_ready:'We built the site, but it did not open when we tried it, so we did not hand it over.',
      security_gate_failed:'We found a problem in the built site that could put its visitors\' information at risk, so we did not hand it over.',
      rights_gate_not_clear:'The site was built and saved, but we could not confirm that everything in it (a picture or a name, for example) may be used, so it is not ready yet.',
      unsupported_dependency:'The site you asked for needs something we cannot build yet.',
      worker_lost:'The build got stuck and we stopped it.',
      result_not_saved:'The change was prepared but we could not save it, so nothing was changed. Try again in a few minutes.',
      checkpoint_unusable:'The build was cut off part-way, and we could not confirm that what was already built was saved intact, so we stopped instead of continuing from it.',
      build_timeout:'The build took too long and we stopped it before it finished.',
      provider_liability_unknown:'The build stopped part-way. It is not known yet whether you were charged for what was already done.',
      worker_exception:'Something went wrong on our side during the build. It was not caused by you.',
      model_budget_exhausted:'The request is too big for one build, and the build stopped before it finished.',
      model_unavailable:'We are very busy right now, and the build was not finished. It is worth waiting a few minutes.',
      page_design_budget:'The page design reached its spending limit for one build, so the build stopped before it finished.',
      page_design_calls:'The page design used all the steps it is allowed in one build, so the build stopped before it finished.',
      site_content_invalid:'We could not prepare valid site content even after correction. The build was not completed; you can try again.',
      site_render_defect:'The content was prepared, but a problem on our side prevented the site from displaying correctly. It was not marked ready; you can try again.',
      model_bad_output:'We received replies, but none was in the format needed to build the site. We stopped before the checks. This was not caused by high demand or a usage limit. You can try again.',
      model_game_rejected:'The build stopped: the game code that was written did not pass our checks even after several repair attempts, so we did not deliver it. This is a problem on our side. You can try again.',
      model_output_exhausted:'The answer ran out of room without any content: we reached the length limit of its answer before anything of the site was written. We stopped before the checks. This was not caused by high demand or a usage limit.',
      attempt_ledger_unavailable:'We could not record the cost of the build, so we stopped before creating the site. Try again in a few minutes.',
      plan_violation:'The build stopped: a step went outside the plan approved for this build. See the technical details.',
      infrastructure_not_configured:'One of the tools needed for the build was not ready on our side, so we did not start building. You can try again.',
      capability_not_configured:'A feature the site needs, such as image creation, was not ready on our side. We stopped before creating the site.',
      release_policy_unavailable:'The build finished, but the quality report needed to mark it ready was not produced, so it was not marked ready. See the technical details.',
      provider_quota_exhausted:'We are very busy right now, and the build was not finished. It is worth waiting a few minutes.',
      model_policy_blocked:'Something went wrong on our side during the build. It was not caused by you.',
      capability_gate_failed:'We could not prepare part of the site (the pictures, for example), so we did not hand it over.',
      image_mismatch:'The generated image does not show what you asked for, so we stopped the build.',
      image_not_described:'To make a picture we needed to know what it should show, and the request did not make it clear, so we stopped before building. Tell us what the picture should show (for example "a photo of each destination") and we continue.'},
    failUnknown:'The build did not succeed because of a problem on our side.', failNotCharged:'You were not charged.', failWrittenAnew:'The game we wrote kept failing, so the next try will write it from scratch.',
    failNext:{ retry:l=>`You can try again: press "${l}".`, edit:l=>`You can change the request and try again: press "${l}".`, input:l=>`Add the missing detail to the request: press "${l}".` },
    failMissing:{ phone:'the phone number', hours:'the opening hours' },
    ownerTech:'Technical details (shown to the owner account only)',
    serverSaid:{ build_contract_invalid:'This plan can no longer be used. Reload the page and approve again.',
      empty_message:'The message is empty. Write something, choose an answer or attach an image.',
      idempotency_conflict:'This request was already sent once with different details. Reload the page and try again.',
      approval_required:'First confirm that I understood the request: press "Yes, that is right" in the chat, then try again.' },
    conflictSaid:{ approval_not_found:"We could not find an approval for this request. Confirm the request in the chat and try again.", approval_used:"This confirmation already started a build. To build again, confirm the request again.", approval_stale:"The confirmation is no longer valid, because something in the request or the price changed since. Confirm the request as it is now.", approval_expired:"The confirmation expired. Confirm the request again to continue.", brief_incomplete:"Some details are still missing from the request. Answer the open questions in the chat, then try again.", requirements_invalid:"Something in the request is not clear enough to build from. Write in the chat what is missing, or change the request." },
    techDetails:'Technical details', previewStarting:'Starting preview…', previewRunning:'Preview is running.',
    previewNotPreviewable:'This version cannot be previewed: ', previewUnavailable:'Preview is not available on this server: ',
    previewFailed:'Preview failed: ', previewExpired:'The preview expired. You can start it again.',
    startPreview:'Start preview',
    duplicateBuild:'This plan is already building or built — showing that build. Update the request to build again.',
    current:'Current', restore:'Restore this version', restored:'Restored as a new version.', noVersions:'No versions yet.',
    modQueued:'Change sent. Building and testing a candidate version…', modReview:'The candidate version passed its checks. What would you like to do?',
    accept:'Accept change', reject:'Reject', modAccepted:'Change accepted and saved as a new version.', modRejected:'Change rejected.',
    modAsks:'A question before we go on: ',modAskedAbout:'You asked: ',modAnswerHint:(send)=>'Write your answer and press "'+send+'". What you asked is kept.',
    modFailed:'Change failed: ', modFailNext:{ retry:l=>`You can try again: write the change and press "${l}".`, edit:l=>`Try wording the request differently: change it and press "${l}".` },
    modStayed:'Your site stayed as it was, and nothing from this change was saved.', modStayedBought:'Your game stayed as it was. What was bought is listed here:', modPlanReview:'This is a proposal: nothing has been built, checked or bought yet. Approve it and start?',
    modPlanAgain:'This is a new estimate for the same plan: nothing more has been bought yet. Approve it and continue?', modAgain:'Try again with the same plan', modAgainHint:'You get a new estimate first: what is already bought and what is left to pay. Nothing is bought before you approve it. A new request instead may buy again.', modFailUnknown:'The change did not succeed because of a problem on our side.',
    modNeedsClarity:l=>`We did not understand exactly what to change, so we changed nothing. Write the change again with one more detail (what to change and where) and press "${l}".`,
    modConflict:l=>`The site changed while we were preparing this change, so we did not apply it. Write the change again and press "${l}".`,
    modErrCodes:{game_question:'We have a question before adding to the game.',game_addition:'We could not add what you asked to the game.',verification_failed:'We could not prepare this change: the new version did not pass our checks.',
      quality_gate_failed:'The change was prepared, but the site did not come out good enough with it, so we did not hand it over.',
      security_gate_failed:'We found a problem in the new version that could put the site\'s visitors\' information at risk, so we did not hand it over.',
      rights_gate_not_clear:'We could not confirm that everything the change adds (a picture or a name, for example) may be used, so we did not hand it over.',
      no_change_produced:'The repair ran, but it made no difference to the site, so there is nothing to approve.',
      'worker_lost':'Working on the change got stuck and we stopped it.',
      'provider_liability_unknown':'Working on the change stopped part-way. It is not known yet whether you were charged for what was already done.',
      'build_timeout':'Working on the change took too long and we stopped it before it finished.',
      worker_exception:'Something went wrong on our side while working on the change. It was not caused by you.',
      result_not_saved:'The change was prepared, but we could not save it.',
      model_unavailable:'We are very busy right now, and the change was not finished. It is worth waiting a few minutes.',
      model_bad_output:'We received replies, but none was in the format needed to prepare the change. We stopped before the checks. This was not caused by high demand or a usage limit.',
      model_game_rejected:'The change stopped: the game code that was written did not pass our checks even after several repair attempts, so nothing was changed. You can try again.',
      model_output_exhausted:'The answer ran out of room without any content: we reached the length limit of its answer before anything of the change was written. We stopped before the checks. This was not caused by high demand or a usage limit.',
      model_budget_exhausted:'The change is too big to do in one go, and we stopped before it finished.',
      attempt_ledger_unavailable:'We could not record the cost of working on the change, so we stopped before starting. Try again in a few minutes.',
      plan_violation:'Working on the change stopped: one of its steps went outside the limits set for it.',
      checkpoint_unusable:'Working on the change was cut off part-way, and we could not confirm that what was already done was saved intact, so we stopped instead of continuing from it.'},
    classification:'Classification',
    gateNames:{verification:'Verification', quality:'Quality', security:'Security', rights:'Rights'},
    checksNotRun:'Checks that did not run', checksNoneRan:'No check ran: the build stopped before the checks.',
    checkNames:{click_through_actions:'a click on every button and link',preview_starts:'trial start-up', behavioural_acceptance:'behaviour check', browser_flow:'browser check', visual_layout_desktop_mobile:'how the page looks on desktop and phone', rtl_verification:'right-to-left layout of the page', qa_review:'quality review', qa_review_blocking_findings:'quality review findings', reviewer_independent_of_author:'a reviewer who is not the author', sandbox_build_and_tests:'code tests', cross_file_consistency:'consistency between files', dependency_allowlist:'approved libraries', approved_criteria_covered:'coverage of the approved requirements', approved_criteria_outside_http:'the language and look you approved', quality_score:'quality score', static_security_scan:'security scan', rights_clear:'rights', acceptance_criteria_defined:'acceptance criteria defined', verification_chain_passed:'all verification stages passing'},
    repairStopped:'Automatic repair stopped',
    repairStops:{not_verified:'The build was not verified: the facts on the page could not be checked against what you wrote, so it was not delivered. No fault was found in it.', resumed_check_not_run:'The build was interrupted and continued, but one of the checks did not run, so the product was not delivered. No new fault was found in it.', resumed_not_repairable:'The build was interrupted and continued, and checking it again found a problem. It cannot be repaired automatically after such an interruption and has to be built again.', design_cost_ceiling:'Automatic repair stopped: the page design reached its spending limit for one build.', design_call_ceiling:'Automatic repair stopped: the page design reached its limit of calls for one build.', time_budget:'Automatic repair stopped: the build reached its time limit, so no further repair round was started.', no_progress_repository_unchanged:'Automatic repair stopped: the last repair round changed no file, so another round would have changed nothing.', no_progress_repository_cycle:'Automatic repair stopped: the repair went back to a version that was already checked and failed.', no_progress_empty_patch:'Automatic repair stopped: the repair round proposed no change.', no_progress_same_failure:'Automatic repair stopped: the repair round ended in exactly the same failure as the round before.', max_repair_rounds:'Automatic repair stopped: the repair rounds allotted to this build are used up.', needs_customer_input:'Automatic repair stopped: a detail only you can give is missing.', test_value_fixed_twice:'Automatic repair stopped: the same expected value in a test was fixed twice, so the build was passed on for a human look.', test_edit_refused:'Automatic repair stopped: the repair tried to change a test in a way that is not allowed and the change was undone, so the build was passed on for a human look.', plan_edit_refused:'Automatic repair stopped: twice the repair only weakened the acceptance plan of the product instead of fixing the code, and both times the change was undone.', repair_model_unavailable:'Automatic repair stopped: no model returned a valid repair (an answer in the wrong format, an answer cut short, or a provider with no credit). The build ended on its best version, with the check results below. You were not charged.'},
    gates:'Checks', usage:'Provider usage', costActual:'Actual cost', costBasis:'Cost basis', warnings:'Warnings',
    requestIds:'Request IDs', tokens:'Tokens (in/out)', none:'None',
    backendMissing:'<b>Building is not available on this server.</b> It needs PostgreSQL and S3 storage. You can sign up, manage projects and see a plan and cost.',
    emailUnverified:'Your email is not verified yet.',
    err401:'Your session expired. Sign in again.',
 errBadCreds:'Wrong email or password. If you have no account, click "Create free account".',
 errAccountExists:'This account already exists. Switch to "Sign in" with the same password.', err402:'Not enough credits or not allowed on your plan: ', tryAgain:'Try again',
    errPlanNotIncluded:'This build is not included in your plan. Upgrade your plan to continue.', errAllowanceExhausted:'Your budget or credits have run out. Add credits or build a smaller project.',
    err403:'You do not have access to this.', err404:'Not found.', err409:'Clarification is needed before continuing.',
    err503:'This service is not configured on the server yet: ', errNet:'Cannot reach the server. Check your connection and try again.', errTimeout:'The server did not answer within 2 minutes. The action may still be running — refresh in a moment before trying again.',
    err5xx:'Server error. Try again in a moment; if it repeats, send a screenshot.', offline:'You are offline. What you see may be out of date; actions work again when the connection returns.',
    err429:'Too many requests in a short time, so we paused for a moment to keep the account safe. Try again in a few minutes.',
    dataPersistent:'Data you enter in the app survives a restart and the next version (no backup yet).',
    shareLabel:'Who can open it', sharePRIVATE:'Only me (private)', shareSHARED:'Anyone with the share link', sharePUBLIC:'Everyone (public)', shareLink:'Share link', dataTemporary:'Temporary data: what you enter is deleted when the preview stops.',
    needPrompt:'Write at least a few words about the app.', needEmail:'Enter an email and a password of at least 10 characters.',
    registered:'Account created.', created:'Project created.', renamed:'Name saved.', archived:'Project archived.',
    downloadReady:'Download started.', untitled:'New project',
    lifecycle:'Full build lifecycle: plan, code, install, build, test, repair, preview and export', operatorDetails:'Details for the server operator',
    b_durable_backend_not_configured:'Building needs a server with PostgreSQL and S3 storage.',
    b_infrastructure:k=>`App infrastructure is not ready: ${k}`, b_image_provider:'Icon and image generation is not configured.',
    b_plan_cannot_authorize_cost:'Your plan does not cover this build.',
    mediaTitle:'Media the build will make', mediaKinds:{'hero/brand visual':'Main image', 'product icon':'Icon', 'media.image.generate':'Image', 'media.video.generate':'Video', 'media.audio.tts':'Voice-over', 'media.audio.music':'Music'}, mediaOptional:'optional',
    planReasons:{'cost class not included in plan':'Your plan does not include a build of this size.', 'monthly credits exhausted':'The monthly credits are used up.', 'paid-provider budget exhausted':"This month's build budget on your plan is used up."},
    b_qa_budget_denied:'The prototype QA budget cannot authorize this build. Check the testing balance or reduce the request.',
    qaBudgetTitle:'Private prototype testing budget', qaBudgetRemaining:'Estimated internal allowance left',
    qaBudgetLimit:'Per-build testing limit', qaBudgetActual:'These are 148AI spend records, not your AI providers’ account balances.',
    b_cost_quote_unknown:'Part of what you asked for has no price yet, so the build cannot start.',
    b_cost_quote_unavailable:'No verified build quote was returned.',
    b_spec_not_approved:'Before the build starts, confirm that I understood the request: press "Yes, that is right".',
    b_plan_not_verified:'The plan is not ready yet. Confirm that I understood the request and I will prepare it: press "Yes, that is right".',
    b_approval_state_unavailable:'We cannot check right now whether you confirmed the request, so no build starts. This is on our side, not yours. Try again in a few minutes.',
    b_brief_stale:'The request changed after you confirmed it. Confirm it as it is now: press "Yes, that is right".',
    readinessBuilt:'The last build finished successfully', readinessNextBlocked:'Another build is not possible right now',     readinessReady:'Build approval can be requested', readinessBlocked:'Build cannot start yet', readinessUnknown:'Project readiness has not been checked', readinessRunning:'Project build in progress', readinessDetails:'Details',
    readinessBlockedHelp:l=>`The build cannot start yet, and we have no exact reason to give you right now. You can change the request and try again: press "${l}".`,
    quoteMissingTitle:'What has no price yet:', quoteMissingHelp:l=>`If you can do without it, take it out of the request and we will build without it: press "${l}".`, quoteUnverified:'Part of what you asked for has no price yet, so the build cannot start.', unknownBlocker:'Further checks are needed before building.',
    k_database:'database', k_auth_session:'sign-in and sessions', k_object_storage:'file storage', k_scheduled_http:'scheduled jobs', k_outbound:'email and webhooks',
    newChat:'New chat · new project', searchProjects:'Search projects', canBuildTitle:'What can be built today', noMatches:'No projects found',
    hideSidebar:'Hide sidebar', showSidebar:'Show sidebar', previewToggle:'Preview', expandPreview:'Enlarge preview', shrinkPreview:'Restore preview size',
    hidePreview:'Close preview', resizePreview:'Drag to resize the preview', send:'Send',
    charsLeft:n=>`${n} characters left in this message`,
    charsAtLimit:n=>`This message is at its limit of ${n} characters, and no more text will fit. You can send the rest in another message.`,
    loadEarlier:'Load earlier messages', loadingEarlier:'Loading earlier messages…',
    tokensNotMeasured:'Not fully measured',
    iconFromUploadedLogo:'The icon of the site (for the browser and the app) will be made from the logo you uploaded.', iconFromBrandLogo:'The icon of the site will be made from the business logo. The logo is not ready yet, so the icon waits for the logo step.',
    logoLeftOutPre:'We could not make a logo that matches ', logoLeftOutPost:', so we built the site without it. You can ask for it again in a new build.',
    imagesLeftOut:'Pictures left out', imageGameArtPre:'We did not add a separate picture for ', imageGameArtPost:' because the art of the game is made in the game\'s own pipeline.', imageGameCodePost:' because the game is painted in code.', imageOverCapPre:'We did not add a picture for ', imageOverCapPost:' because the site reached its cap of 50 pictures.', imageUnjudgeablePre:'We did not make a picture for ', imageUnjudgeablePost:' because there is no way to check that it fits the subject; you can word the subject more clearly in a new build.',
    imageLeftOutPre:'We could not make a picture that matches ', imageLeftOutPost:', so we built the site without it. You can ask for it again in a new build.',
    legalQuestions:'Questions for your lawyer (not checked against any law)',
    chatPlaceholder:'Describe what you want to build or change…', you:'You', assistant:'148AI', language:'Language', docTitle:'148AI · Creator workspace',
    aiFallback:'This reply was built from fixed rules, without an AI model.',
    tab_req:'Requirements', tab_plan:'Plan & cost', tab_build:'Build', tab_change:'Change', tab_versions:'Versions', tab_details:'Details', tab_built:'Product',
    actShowPlan:'Show summary, plan and cost', actApprove:'Approve and start building', actApproveSpec:'Yes, that is right',
    windowsTitle:'Windows on the site', windowsHint:'Tick each window you want on the site. A window left unticked is not built.',
    canonAck:'I confirm building without the missing details above (they are not invented; the part that needs them is left out)', actConfirmMod:'Send this change',
    delegateShort:'Choose for me', convNotReady:'The conversation is not installed on this server yet (database migration 036 pending). Guided questions still work.', fallbackNote:'The conversation is not installed on this server yet, so I switched to the guided questions. They are in the "Requirements" tab and are saved.', archTitle:'Work plan (departments and tasks)', feasibility:'Feasibility', layer:'Step',
    f_FEASIBLE:'Technically feasible', f_FEASIBLE_WITH_CONSTRAINTS:'Technically feasible with limitations', f_BLOCKED:'Blocked for now', f_UNSUPPORTED:'Not supported yet', f_UNKNOWN:'Unknown',
    constraints:'Limitations', ifNeeded:'if needed', tasksTitle:'Technical details: who does what (from the server records)', buildRunning:'Build running', phaseQueued:'waiting in the queue', phaseRecovering:'back in the queue after a fault', phaseCancelled:'cancelled', interpreterNote:'Interpreted with fixed rules (no AI model)',
    ts_SUCCEEDED:'done', ts_RUNNING:'running', ts_PENDING:'waiting', ts_READY:'ready', ts_FAILED:'failed', ts_BLOCKED:'blocked', ts_CANCELLED:'not run', ts_REPAIRING:'repairing', ts_NOT_RECORDED:'not recorded',
  },
  // Arabic (2026-11-22): translated from the Hebrew by three agents, each batch independently reviewed and corrected;
  // customer words, never system words (omni_prod/customer_words.py), second person plural as in Hebrew.
  ar: {
    skip: "الانتقال إلى المحتوى",
    projects: "المشاريع",
    manage: "إدارة",
    logout: "تسجيل الخروج",
    hero: "صِفوا تطبيق الويب الخاص بكم.",
    lead: "148AI تخطّط له وتبنيه وتختبره وتعرضه.",
    how1: "تكتبون ما يجب أن يفعله التطبيق ولمن.",
    how2: "تحصلون على خطة وحدّ أقصى للتكلفة، وتوافقون عليها.",
    how3: "تشاهدون البناء، وتجرّبونه في المعاينة، وتُجرون تغييرات، وتنزّلون الكود.",
    signinTitle: "تسجيل الدخول إلى الحساب",
    email: "البريد الإلكتروني",
    password: "كلمة المرور",
    passwordHint: "10 أحرف على الأقل.",
    showPassword: "إظهار كلمة المرور",
    hidePassword: "إخفاء كلمة المرور",
    login: "تسجيل الدخول",
    register: "إنشاء حساب مجاني",
    firstProject: "مشروعكم الأول",
    projectName: "اسم المشروع",
    createProject: "إنشاء مشروع",
    request: "ماذا تريدون أن تبنوا؟",
    build: "متابعة",
    planHint: "لا نبدأ البناء ولا نحصّل أي مبلغ قبل أن توافقوا على الملخّص والتكلفة.",
    expandWriting: "توسيع مساحة الكتابة",
    collapseWriting: "العودة إلى مساحة الكتابة الصغيرة",
    writingDialog: "كتابة طلب طويل",
    modeLegend: "كيف تريدون المتابعة؟",
    modeGuided: "محادثة موجّهة",
    modeGuidedHint: "سنطرح بعض الأسئلة القصيرة — عن الألوان ونوع الخط والأسلوب أيضًا. يمكنكم الإجابة \"لا تفضيل لديّ\".",
    modeRecommend: "148AI توصي وتختار",
    modeRecommendHint: "سنختار لكم بحسب ما كتبتم، وسترون كل شيء في الملخّص قبل الموافقة.",
    discTitle: "لنحدّد الطلب بدقّة",
    discProgress: (a, r) => `${a} قرارات · بقي ${r}`,
    why: "لماذا نسأل: ",
    delegate: "لا تفضيل لديّ — اختاروا عنّي",
    delegateWill: v => `(سنختار: ${v})`,
    suggestedFromRequest: "(بحسب ما كتبتم)",
    next: "متابعة",
    skipGroup: "تخطّوا هذه الأسئلة",
    pauseNote: "كل شيء محفوظ. يمكنكم العودة والمتابعة حتى بعد تحديث الصفحة أو من جهاز آخر.",
    decided: "ما قرّرناه حتى الآن",
    change: "تغيير",
    save: "حفظ",
    cancel: "إلغاء",
    needAnswer: q => `نحتاج إلى إجابة عن: ${q}`,
    discDone: "انتهينا. هذا هو الملخّص — راجعوه قبل الموافقة.",
    showSummary: "عرض الملخّص والتكلفة",
    src_message: "من طلبكم",
    src_answer: "إجابتكم",
    src_delegated: "اخترناه لكم",
    src_default: "الخيار الافتراضي",
    sumGoal: "الهدف",
    sumIncluded: "مشمول",
    sumExcluded: "غير مشمول في هذه المرحلة",
    semanticTitle: "هكذا فهمنا الطلب",
    semanticIncluded: "مطلوب في المنتج",
    semanticExcluded: "لم يُطلب",
    semanticUncertain: "يحتاج إلى توضيح",
    sumAssumptions: "قرارات اخترناها لكم (يمكن تغييرها)",
    updateRequest: "تحديث الطلب",
    approveBuild: "الموافقة وبدء البناء",
    approvalExpired: "انتهت صلاحية الموافقة. راجعوا الملخّص ووافقوا مرة أخرى.",
    builtTitle: "ما تم بناؤه حتى الآن",
    newBuild: "منتج جديد في مشروع جديد",
    newProjectPlus: "+ مشروع جديد",
    newProjectHint: "لكل منتج مشروعه الخاص. أعطوه اسمًا، ثم صِفوا ما تريدون بناءه.",
    nameRequired: "يجب إعطاء المشروع اسمًا.",
    builtVersion: "النسخة الحالية",
    files: "ملفات",
    progress: "تقدّم البناء",
    modifyTitle: "ماذا تريدون أن تغيّروا؟",
    modifySend: "إرسال التغيير",
    versions: "النسخ",
    evidence: "تفاصيل تقنية وأدلة",
    refresh: "تحديث",
    openTab: "فتح في صفحة جديدة",
    noPreview: "سيظهر التطبيق هنا بعد انتهاء البناء.",
    download: "تنزيل الكود المصدري (ZIP)",
    publish: "نشر",
    publishNotConfigured: "النشر على الإنترنت غير متاح بعد. يمكنكم تنزيل الكود وتجربته في المعاينة.",
    manageProject: "إدارة المشروع",
    rename: "تغيير الاسم",
    saveName: "حفظ الاسم",
    archive: "نقل إلى الأرشيف",
    newProject: "مشروع جديد",
    close: "إغلاق",
    promptPlaceholder: "مثلًا: نظام لإدارة المواعيد لصالون حلاقة، مع تقويم للحلّاقين، وحجز ذاتي للزبائن، وتذكيرات عبر البريد الإلكتروني.",
    propTitle: "اقتراحكم",
    propLooks: "هكذا سيبدو",
    propGeneric: "اقتراح عام",
    propEstimate: "تقدير",
    propPrice: "سعر البناء",
    propIncluded: "مشمول",
    propExcluded: "غير مشمول",
    propFacts: "تفاصيلكم، كما كتبتموها",
    propApprove: "الموافقة وبدء البناء",
    propChange: "تغيير شيء ما",
    propEdit: "تغيير",
    propUp: "نقل إلى الأعلى",
    propDown: "نقل إلى الأسفل",
    propRemove: "إزالة",
    propSave: "حفظ",
    propUndo: "التراجع عن التغيير الأخير",
    propApproving: "جارٍ الموافقة وبدء البناء…",
    propNotYet: "الاقتراح غير جاهز بعد: سنستكمل التفاصيل في المحادثة.",
    planTitle: "الخطة",
    understood: "ما فهمناه",
    roles: "المستخدمون",
    data: "البيانات",
    integrations: "الربط",
    capabilities: "القدرات التي يحتاجها البناء",
    dismissBtn: "لم أطلب هذا", dismissedTitle: "أزلتم من الخطة", dismissRestore: "أعيدوه", dismissSaving: "نحدّث الخطة…",
    dismissStillNeeded: "لا يمكن إزالة هذا: شيء آخر في الخطة يحتاج إليه.", dismissFailed: "لم نتمكن من الإزالة. حاولوا مرة أخرى.",
    dismissRemoved: n => `أزلنا من الخطة: ${n}. تم تحديث السعر.`, dismissRestored: n => `أعدنا إلى الخطة: ${n}. تم تحديث السعر.`,
    dismissApproveAgain: " لبدء البناء، وافقوا على الخطة مرة أخرى: الزر في الأسفل.", dismissReady: " يمكنكم بدء البناء.", dismissStillBlocked: " ما زالت الخطة محجوبة: ",
    infrastructure: "ما يحتاجه التطبيق",
    cost: "التكلفة",
    estimated: "تقدير",
    maximum: "الحد الأقصى الموافق عليه",
    questions: "أسئلة قبل أن نبدأ",
    blockersTitle: "ما العائق الآن",
    creditsRequired: "سعر البناء (يُخصم من رصيدكم)",
    creditsRemaining: "رصيدكم",
    quoteStatus: "السعر",
    confirm: "الموافقة وبدء البناء",
    editRequest: "تعديل الطلب",
    costUnknown: "لا يمكن حسابه",
    byPipeline: "ضمن البناء",
    byProvider: "خدمة خارجية",
    required: "مطلوب",
    optional: "اختياري",
    st_LIVE: "فعّال",
    st_PARTIAL: "مُعدّ، لم يُفحص",
    st_NOT_CONFIGURED: "غير مُعدّ",
    st_BLOCKED: "متوقف",
    st_SELF_CONTAINED: "مدمج في التطبيق",
    st_PRICED: "تمت الموافقة",
    st_UNKNOWN: "لا يوجد سعر بعد",
    st_NOT_AUTHORIZED: "لم تتم الموافقة",
    stepPlanning: "التخطيط",
    stepContract: "عقد البناء",
    stepInfra: "الأساس",
    stepAssets: "المواد (أيقونة وصور)",
    stepGenerate: "إنشاء الكود والبناء والفحوصات والإصلاحات",
    stepGates: "فحوصات الجودة والأمان والحقوق",
    stepPreview: "المعاينة",
    noteGenerate: "البناء والفحوصات والإصلاحات تجري في خطوة واحدة. يُعرض عدد جولات الإصلاح في النهاية.",
    repairs: n=>`جولات الإصلاح: ${n}`,
    queued: "في قائمة الانتظار",
    queuedNext: "في قائمة الانتظار: بناؤكم هو التالي",
    queuedAhead: n=>`في قائمة الانتظار: ${n === 1 ? 'مهمة واحدة' : n === 2 ? 'مهمتان' : n <= 10 ? n + ' مهام' : n + ' مهمة'} قبل بنائكم`,
    started: "بدأ البناء",
    buildReady: "اكتمل البناء بنجاح.",
    buildFailed: "فشل البناء",
    openDraftPreview: "افتحوا المسودة في المعاينة (لم تجتز كل الفحوصات)",
    stopBuild: "إيقاف البناء",
    stopChange: "إيقاف التغيير",
    stopChangeConfirm: "هل تريدون إيقاف التغيير؟ لن يُخصم منكم إلا مقابل ما استُخدم بالفعل.",
    modCancelled: "تم إيقاف التغيير.",
    stopConfirm: "هل تريدون إيقاف البناء؟ لن يُخصم منكم إلا مقابل ما استُخدم بالفعل، ولن تُنشأ النسخة.",
    stopping: "سيتم الإيقاف عند انتهاء الخطوة الحالية. يستغرق ذلك عادةً بضع دقائق، لكن خطوة طويلة للنموذج قد تستمر حتى ساعة.",
    buildCancelled: "تم إيقاف البناء. لن يُخصم منكم إلا مقابل ما استُخدم بالفعل.",
    liveLog: "ما يحدث الآن",
    logEmpty: "نستعد للبناء…",
    logNoBuild: "لا يوجد بناء في هذا المشروع بعد.",
    logGameReturn: "اجتازت اللعبة كل الفحوصات بالفعل. نحسّن الآن شيئًا يبدو غير صحيح في صورها. الإيقاف الآن يعني التخلي عن اللعبة الجاهزة.",
    logResumed: "انقطع البناء في منتصفه. نتابع من آخر نقطة محفوظة، دون البدء من جديد.",
    logRestarted: "توقف البناء لدينا في المنتصف. نبدأ من جديد من البداية.",
    checkingApproval: "نتحقق من الموافقة والميزانية — لم يبدأ البناء بعد.",
    uiEmpty: "جاء الموقع الذي بُني فارغًا",
    uiMissing: {"form":"استمارة","input":"حقول إدخال","button":"زر","table":"جدول","content":"محتوى"},
    uiMissingLead: "ينقصه",
    uiEmptyTail: "لذلك لم نسلّمه.",
    errCodes: {"game_question":"لدينا سؤال قبل الإضافة إلى اللعبة.","game_addition":"لم نتمكن من إضافة ما طلبتموه إلى اللعبة.","page_design_calls":"استنفد تصميم الصفحات جميع الخطوات المسموح له بها في بناء واحد، لذلك توقف البناء قبل أن ينتهي.","page_design_budget":"بلغ تصميم الصفحات حدّ الإنفاق المخصص له في بناء واحد، لذلك توقف البناء قبل أن ينتهي.","preview_no_build_queue":"لا يمكن البناء في هذه النسخة التجريبية من 148AI، لذلك لم يبدأ البناء.","build_not_found":"لم يبدأ البناء بسبب عطل لدينا.","verification_failed":"لم ننجح في بناء الموقع هذه المرة.","needs_customer_input":"تنقص معلومة لا يستطيع تقديمها إلا أنتم، لذلك أوقفنا البناء. لن نختلقها.","release_policy_failed":"بنينا الموقع، لكنه لم يجتز فحوصاتنا، لذلك لم نسلّمه.","quality_gate_failed":"بُني الموقع لكنه لم يخرج بجودة كافية، لذلك لم نسلّمه.","preview_not_ready":"بنينا الموقع، لكنه لم يُفتح عندما جرّبناه، لذلك لم نسلّمه.","security_gate_failed":"وجدنا في الموقع الذي بُني مشكلة قد تعرّض معلومات زوّاره للخطر، لذلك لم نسلّمه.","rights_gate_not_clear":"بُني الموقع وحُفظ، لكننا لم نتمكن من التأكد من أنه مسموح استخدام كل ما فيه (مثلًا صورة أو اسم)، لذلك ليس جاهزًا بعد.","unsupported_dependency":"الموقع الذي طلبتموه يحتاج إلى شيء لا نعرف كيف نبنيه بعد.","worker_lost":"علِق البناء فأوقفناه.","result_not_saved":"تم تجهيز التغيير لكننا لم ننجح في حفظه، ولذلك لم نغيّر شيئا. حاولوا مرة أخرى بعد بضع دقائق.","checkpoint_unusable":"انقطع البناء في منتصفه، ولم نتمكن من التأكد من أن ما بُني حتى الآن حُفظ كما يجب، لذلك توقفنا بدل المتابعة منه.","build_timeout":"استغرق البناء وقتًا أطول من اللازم، فأوقفناه قبل أن ينتهي.","provider_liability_unknown":"توقف البناء في منتصفه. لا يُعرف بعد إن كان قد خُصم منكم مقابل ما أُنجز حتى الآن.","worker_exception":"حدث خلل لدينا أثناء البناء. هذا ليس بسببكم.","model_budget_exhausted":"الطلب كبير جدًا على بناء واحد، وقد توقف البناء قبل أن ينتهي.","model_unavailable":"هناك ضغط كبير لدينا حاليًا، ولم يكتمل البناء. يُستحسن الانتظار بضع دقائق.","provider_quota_exhausted":"هناك ضغط كبير لدينا حاليًا، ولم يكتمل البناء. يُستحسن الانتظار بضع دقائق.","model_policy_blocked":"حدث خلل لدينا أثناء البناء. هذا ليس بسببكم.","capability_gate_failed":"لم نتمكن من تجهيز جزء من الموقع (مثلًا الصور)، لذلك لم نسلّمه.","image_mismatch":"الصورة التي أُنشئت لا تُظهر ما طلبتموه، لذلك أوقفنا البناء.","image_not_described":"لإنشاء صورة كنا بحاجة لمعرفة ما تُظهره، ولم يكن ذلك واضحًا في الطلب، فتوقفنا قبل البناء. اكتبوا ما يجب أن تُظهره الصورة (مثلًا \"صورة لكل وجهة\") ونكمل.","site_content_invalid":"لم نتمكن من إعداد محتوى سليم للموقع حتى بعد التصحيح. لم يكتمل البناء، ويمكنكم المحاولة مرة أخرى.","site_render_defect":"أُعدّ المحتوى، لكن عطلًا لدينا منع عرض الموقع بشكل سليم، فلم نعتبره جاهزًا. يمكنكم المحاولة مرة أخرى.","model_bad_output":"تلقّينا ردودًا، لكن لم يكن أيّ منها بالشكل اللازم للبناء، فتوقفنا قبل الفحوصات. هذا ليس بسبب ضغط أو حدّ استخدام. يمكنكم المحاولة مرة أخرى.","model_game_rejected":"توقف البناء: شيفرة اللعبة التي كُتبت لم تجتز فحوصاتنا حتى بعد عدة محاولات إصلاح، لذلك لم نسلّمها. هذه مشكلة من جانبنا. يمكن المحاولة مرة أخرى.","model_output_exhausted":"انتهت الإجابة دون أي محتوى: وصلنا إلى حدّ طول الإجابة قبل أن يُكتب أي شيء من الموقع. توقفنا قبل الفحوصات. هذا ليس بسبب ضغط أو حدّ استخدام.","attempt_ledger_unavailable":"لم نتمكن من تسجيل تكاليف البناء، لذلك توقفنا قبل أن نبدأ بإنشاء الموقع. يمكنكم المحاولة مرة أخرى بعد بضع دقائق.","plan_violation":"توقف البناء: إحدى المراحل خرجت عن الخطة التي وافقتم عليها لهذا البناء. التفصيل في «تفاصيل تقنية».","infrastructure_not_configured":"إحدى الأدوات اللازمة للبناء لم تكن جاهزة لدينا، لذلك لم نبدأ البناء. هذا عطل لدينا. يمكنكم المحاولة مرة أخرى.","capability_not_configured":"إحدى القدرات التي يحتاجها الموقع، مثل إنشاء الصور، لم تكن جاهزة لدينا بعد، فتوقف البناء قبل الإنشاء.","release_policy_unavailable":"انتهى البناء، لكن تقرير الجودة اللازم لاعتباره جاهزًا لم يُنشأ، لذلك لم نعتبره جاهزًا. التفصيل في «تفاصيل تقنية»."},
    failUnknown: "لم ينجح البناء بسبب عطل لدينا.",
    failNotCharged: "لم يُخصم منكم أي مبلغ.",
    failWrittenAnew: "اللعبة التي كتبناها فشلت مرة بعد مرة، لذلك سنكتبها من جديد في المحاولة القادمة.",
    failNext: { edit: l=>`يمكنكم تغيير الطلب والمحاولة مرة أخرى: اضغطوا على "${l}".`, input: l=>`اكتبوا التفصيل الناقص في الطلب: اضغطوا على "${l}".`, retry: l=>`يمكنكم المحاولة مرة أخرى: اضغطوا على "${l}".` },
    failMissing: {"phone":"رقم الهاتف","hours":"ساعات العمل"},
    ownerTech: "تفاصيل تقنية (تظهر لحساب المالك فقط)",
    serverSaid: {"build_contract_invalid":"هذه الخطة لم تعد سارية. أعيدوا تحميل الصفحة ووافقوا مرة أخرى.","empty_message":"الرسالة فارغة. اكتبوا شيئًا أو اختاروا إجابة أو أرفقوا صورة.","idempotency_conflict":"سبق أن أُرسل هذا الطلب بتفاصيل مختلفة. أعيدوا تحميل الصفحة وحاولوا مرة أخرى.","approval_required":"يجب أولًا تأكيد أنني فهمت الطلب بشكل صحيح: اضغطوا في المحادثة على \"نعم، هذا صحيح\"، ثم حاولوا مرة أخرى."},
    conflictSaid: {"approval_not_found": "لم نجد تأكيدًا لهذا الطلب. أكّدوا الطلب في المحادثة وحاولوا مرة أخرى.", "approval_used": "هذا التأكيد بدأ بناءً بالفعل. لبناء مرة أخرى، أكّدوا الطلب من جديد.", "approval_stale": "لم يعد التأكيد صالحًا، لأن شيئًا في الطلب أو في السعر تغيّر منذ ذلك الحين. أكّدوا الطلب كما هو الآن.", "approval_expired": "انتهت صلاحية التأكيد. أكّدوا الطلب مرة أخرى للمتابعة.", "brief_incomplete": "ما زالت هناك تفاصيل ناقصة في الطلب. أجيبوا عن الأسئلة المفتوحة في المحادثة ثم حاولوا مرة أخرى.", "requirements_invalid": "شيء في الطلب غير واضح بما يكفي للبناء عليه. اكتبوا في المحادثة ما الناقص، أو غيّروا الطلب."},
    techDetails: "تفاصيل تقنية",
    previewStarting: "نشغّل المعاينة…",
    previewRunning: "المعاينة تعمل.",
    previewNotPreviewable: "لا يمكن معاينة هذه النسخة: ",
    previewUnavailable: "المعاينة غير متاحة حاليًا: ",
    previewFailed: "فشلت المعاينة: ",
    previewExpired: "انتهت صلاحية المعاينة. يمكنكم تشغيلها من جديد.",
    startPreview: "تشغيل المعاينة",
    duplicateBuild: "هذه الخطة قيد البناء أو بُنيت بالفعل — نعرض البناء الموجود. لإعادة البناء، حدّثوا الطلب.",
    current: "الحالية",
    restore: "استعادة هذه النسخة",
    restored: "تمت الاستعادة. أُنشئت نسخة جديدة.",
    noVersions: "لا توجد نسخ بعد.",
    modQueued: "أُرسل التغيير. نبني نسخة مرشّحة ونفحصها…",
    modReview: "اجتازت النسخة المرشّحة الفحوصات. ماذا تريدون أن تفعلوا؟",
    accept: "الموافقة على التغيير",
    reject: "رفض",
    modAccepted: "تمت الموافقة على التغيير وحُفظ كنسخة جديدة.",
    modRejected: "تم رفض التغيير.",
    "modAsks":"سؤال قبل المتابعة: ",modAskedAbout:"طلبتم: ",modAnswerHint:(send)=>"اكتبوا الإجابة واضغطوا '"+send+"'. طلبكم محفوظ.",
    modFailed: "فشل التغيير: ",
    modFailNext: { retry: l=>`يمكنكم المحاولة مرة أخرى: اكتبوا التغيير واضغطوا على "${l}".`, edit: l=>`جرّبوا صياغة الطلب بشكل مختلف: عدّلوه واضغطوا على "${l}".` },
    modStayed: "بقي موقعكم كما كان، ولم يُحفظ أي شيء من هذا التغيير.",
    modStayedBought: "بقيت لعبتكم كما كانت. ما تم شراؤه مذكور هنا:",
    modPlanReview: "هذا اقتراح: لم يُبنَ ولم يُفحص ولم يُشترَ أي شيء بعد. هل توافقون وتبدؤون؟",
    modPlanAgain: "هذا تقدير جديد للخطة نفسها: لم يُشترَ أي شيء إضافي بعد. هل توافقون وتتابعون؟",
    modAgain: "المحاولة مجدداً بالخطة نفسها",
    modAgainHint: "ستحصلون أولاً على تقدير جديد: ما تم شراؤه وما تبقى للدفع. لن يُشترى أي شيء قبل موافقتكم. أما الطلب الجديد فقد يشتري مرة أخرى.",
    modFailUnknown: "لم ينجح التغيير بسبب عطل لدينا.",
    modNeedsClarity: l=>`لم نفهم بالضبط ما الذي يجب تغييره، لذلك لم نغيّر شيئًا. اكتبوا التغيير مرة أخرى مع تفصيل إضافي (ماذا نغيّر وأين) واضغطوا على "${l}".`,
    modConflict: l=>`تغيّر الموقع أثناء تجهيزنا لهذا التغيير، لذلك لم نطبّقه. اكتبوا التغيير مرة أخرى واضغطوا على "${l}".`,
    modErrCodes: {"game_question":"لدينا سؤال قبل الإضافة إلى اللعبة.","game_addition":"لم نتمكن من إضافة ما طلبتموه إلى اللعبة.","verification_failed":"لم ننجح في تجهيز هذا التغيير: لم تجتز النسخة الجديدة فحوصاتنا.","quality_gate_failed":"جُهّز التغيير، لكن الموقع لم يخرج معه بجودة كافية، لذلك لم نسلّمه.","security_gate_failed":"وجدنا في النسخة الجديدة مشكلة قد تعرّض معلومات زوّار الموقع للخطر، لذلك لم نسلّمها.","rights_gate_not_clear":"لم نتمكن من التأكد من أنه مسموح استخدام كل ما يضيفه التغيير (مثلًا صورة أو اسم)، لذلك لم نسلّمه.","no_change_produced":"جرى الإصلاح، لكنه لم يُحدث أي فرق في الموقع، فلا شيء للموافقة عليه.","worker_lost":"علِقت معالجة التغيير فأوقفناها.","provider_liability_unknown":"توقفت معالجة التغيير في منتصفها. لا يُعرف بعد إن كان قد خُصم منكم مقابل ما أُنجز حتى الآن.","build_timeout":"استغرقت معالجة التغيير وقتًا أطول من اللازم، فأوقفناها قبل أن تنتهي.","worker_exception":"حدث خلل لدينا أثناء معالجة التغيير. هذا ليس بسببكم.","result_not_saved":"جُهّز التغيير، لكننا لم نتمكن من حفظه.","model_unavailable":"هناك ضغط كبير لدينا حاليًا، ولم يكتمل التغيير. يُستحسن الانتظار بضع دقائق.","model_bad_output":"تلقّينا ردودًا، لكن لم يكن أيّ منها بالشكل اللازم لتجهيز التغيير، فتوقفنا قبل الفحوصات. هذا ليس بسبب ضغط أو حدّ استخدام.","model_game_rejected":"توقف التغيير: شيفرة اللعبة التي كُتبت لم تجتز فحوصاتنا حتى بعد عدة محاولات إصلاح، لذلك لم نغيّر شيئًا. يمكن المحاولة مرة أخرى.","model_output_exhausted":"انتهت الإجابة دون أي محتوى: وصلنا إلى حدّ طول الإجابة قبل أن يُكتب أي شيء من التغيير. توقفنا قبل الفحوصات. هذا ليس بسبب ضغط أو حدّ استخدام.","model_budget_exhausted":"التغيير كبير جدًا على مرة واحدة، وتوقفت معالجته قبل أن تنتهي.","attempt_ledger_unavailable":"لم نتمكن من تسجيل تكلفة معالجة التغيير، لذلك توقفنا قبل أن نبدأ. يمكنكم المحاولة مرة أخرى بعد بضع دقائق.","plan_violation":"توقفت معالجة التغيير: خرجت إحدى مراحلها عن الحدود المقررة لها.","checkpoint_unusable":"انقطعت معالجة التغيير في منتصفها، ولم نتمكن من التأكد من أن ما أُنجز حتى الآن حُفظ كما يجب، لذلك توقفنا بدل المتابعة منه."},
    classification: "التصنيف",
    gateNames: {"verification":"التحقق","quality":"الجودة","security":"الأمان","rights":"الحقوق"},
    checksNotRun: "فحوصات لم تُجرَ",
    checksNoneRan: "لم يُجرَ أي فحص: توقف البناء قبل الفحوصات.",
    checkNames: {"click_through_actions":"فحص النقر على كل زر ورابط","preview_starts":"تشغيل تجريبي","behavioural_acceptance":"فحص السلوك","browser_flow":"فحص في المتصفح","visual_layout_desktop_mobile":"مظهر الصفحة على الحاسوب والهاتف","rtl_verification":"اتجاه الكتابة من اليمين إلى اليسار","qa_review":"مراجعة الجودة","qa_review_blocking_findings":"ملاحظات مراجعة الجودة","reviewer_independent_of_author":"مراجِع غير الكاتب","sandbox_build_and_tests":"فحوصات الكود","cross_file_consistency":"الاتساق بين الملفات","dependency_allowlist":"مكتبات معتمدة","approved_criteria_covered":"تغطية المتطلبات التي تمت الموافقة عليها","approved_criteria_outside_http":"اللغة والمظهر اللذان وافقتم عليهما","quality_score":"درجة الجودة","static_security_scan":"فحص الأمان","rights_clear":"الحقوق","acceptance_criteria_defined":"تحديد متطلبات القبول","verification_chain_passed":"اجتياز جميع مراحل الفحص"},
    repairStopped: "توقف الإصلاح التلقائي",
    repairStops: {"resumed_check_not_run":"انقطع البناء ثم استُكمل، لكن أحد الفحوصات لم يعمل، لذلك لم يُسلَّم المنتج. لم يُعثر فيه على خلل جديد.","resumed_not_repairable":"انقطع البناء ثم استُكمل، وعند إعادة الفحص ظهرت مشكلة. لا يمكن إصلاحها تلقائيًا بعد انقطاع كهذا، ويجب البناء من جديد.","design_cost_ceiling":"توقف الإصلاح التلقائي: بلغ تصميم الصفحات حدّ الإنفاق المخصص له في بناء واحد.","design_call_ceiling":"توقف الإصلاح التلقائي: بلغ تصميم الصفحات الحد الأقصى لعدد الاستدعاءات في بناء واحد.","time_budget":"توقف الإصلاح التلقائي: وصل البناء إلى الحد الزمني المخصص له، لذلك لم تبدأ جولة إصلاح أخرى.","no_progress_repository_unchanged":"توقف الإصلاح التلقائي: جولة الإصلاح الأخيرة لم تغيّر أي ملف، لذلك لم تكن جولة أخرى لتغيّر شيئًا.","no_progress_repository_cycle":"توقف الإصلاح التلقائي: عاد الإصلاح إلى نسخة سبق فحصها وفشلت.","no_progress_empty_patch":"توقف الإصلاح التلقائي: لم تقترح جولة الإصلاح أي تغيير.","no_progress_same_failure":"توقف الإصلاح التلقائي: انتهت جولة الإصلاح بالفشل نفسه تمامًا كالجولة التي سبقتها.","max_repair_rounds":"توقف الإصلاح التلقائي: نفدت جولات الإصلاح المخصصة لهذا البناء.","needs_customer_input":"توقف الإصلاح التلقائي: تنقص معلومة لا يستطيع تقديمها إلا أنتم.","test_value_fixed_twice":"توقف الإصلاح التلقائي: صُحّحت القيمة المتوقعة نفسها في أحد الفحوصات مرتين، لذلك أُحيل البناء إلى فحص يدوي.","test_edit_refused":"توقف الإصلاح التلقائي: حاول الإصلاح تغيير أحد الفحوصات بطريقة غير مسموحة وأُلغي التغيير، لذلك أُحيل البناء إلى فحص يدوي.","plan_edit_refused":"توقف الإصلاح التلقائي: مرتين كان التغيير الوحيد في الإصلاح إضعاف خطة فحص المنتج بدلًا من إصلاح الشيفرة، وأُلغي التغيير في المرتين.","repair_model_unavailable":"توقف الإصلاح التلقائي: لم تُرجِع أيُّ أداة من أدوات الذكاء الاصطناعي إصلاحًا صالحًا (إجابة بصيغة غير صحيحة، أو إجابة مقطوعة، أو خدمة خارجية بلا رصيد). انتهى البناء بأفضل نسخة، مع نتائج الفحوصات أدناه. لم يُخصم منكم أي مبلغ."},
    gates: "الفحوصات",
    usage: "الخدمات الخارجية",
    costActual: "التكلفة الفعلية",
    costBasis: "أساس التكلفة",
    warnings: "تحذيرات",
    requestIds: "معرّفات الطلبات",
    tokens: "التوكنات (إدخال/إخراج)",
    none: "لا يوجد",
    backendMissing: "<b>البناء غير متاح حاليًا.</b> المشكلة لدينا، وليست لديكم. يمكنكم إنشاء حساب وإدارة المشاريع ورؤية خطة وتكلفة.",
    emailUnverified: "لم يتم التحقق من البريد الإلكتروني بعد.",
    err401: "انتهت صلاحية تسجيل الدخول. سجّلوا الدخول مرة أخرى.",
    errBadCreds: "البريد الإلكتروني أو كلمة المرور غير صحيحة. إذا لم يكن لديكم حساب — اضغطوا \"إنشاء حساب مجاني\".",
    errAccountExists: "هذا الحساب موجود بالفعل. انتقلوا إلى \"تسجيل الدخول\" بكلمة المرور نفسها.",
    err402: "لا يوجد رصيد كافٍ لهذا البناء: ",
    tryAgain: "حاولوا مرة أخرى",
    errPlanNotIncluded: "هذا البناء أكبر مما هو مشمول لديكم. يمكنكم طلب أشياء أقل، وعندها سيكون ضمن المشمول.",
    errAllowanceExhausted: "نفد الرصيد. يمكنكم بناء موقع أصغر.",
    err403: "لا توجد صلاحية لهذا الإجراء.",
    err404: "غير موجود.",
    err409: "نحتاج إلى توضيح قبل المتابعة.",
    err503: "هذه الخدمة غير متاحة بعد: ",
    errNet: "لا يوجد اتصال بنا. تحققوا من اتصالكم بالإنترنت وحاولوا مرة أخرى.",
    errTimeout: "لم نتلقَّ ردًا خلال 2 دقيقة. ربما لا تزال العملية جارية — حدّثوا الصفحة بعد لحظة قبل أن تحاولوا مرة أخرى.",
    err5xx: "حدث خلل لدينا. حاولوا مرة أخرى بعد لحظة؛ وإذا تكرر ذلك، أرسلوا لقطة شاشة.",
    err429: "طلبات كثيرة جدًا في وقت قصير، لذلك توقفنا للحظة لحماية الحساب. حاولوا مرة أخرى بعد بضع دقائق.",
    offline: "لا يوجد اتصال بالإنترنت. ما يظهر قد لا يكون محدّثًا؛ ستعود الإجراءات للعمل عند عودة الاتصال.",
    dataPersistent: "البيانات التي تُدخلونها في التطبيق تبقى محفوظة حتى بعد إعادة التشغيل وفي النسخة التالية (لا توجد نسخة احتياطية بعد).",
    shareLabel: "من يمكنه فتحه",
    sharePRIVATE: "أنا فقط (خاص)",
    shareSHARED: "كل من لديه رابط المشاركة",
    sharePUBLIC: "الجميع (عام)",
    shareLink: "رابط المشاركة",
    dataTemporary: "بيانات مؤقتة: ما تُدخلونه سيُحذف عند توقف المعاينة.",
    needPrompt: "اكتبوا بضع كلمات على الأقل عن التطبيق.",
    needEmail: "أدخلوا بريدًا إلكترونيًا وكلمة مرور من 10 أحرف على الأقل.",
    registered: "تم إنشاء الحساب.",
    created: "تم إنشاء المشروع.",
    renamed: "تم حفظ الاسم.",
    archived: "نُقل المشروع إلى الأرشيف.",
    downloadReady: "بدأ التنزيل.",
    untitled: "مشروع جديد",
    lifecycle: "دورة بناء كاملة: تخطيط، كود، تثبيت، بناء، فحوصات، إصلاحات، معاينة وتصدير",
    operatorDetails: "تفاصيل لفريقنا",
    b_durable_backend_not_configured: "البناء غير متاح حاليًا. المشكلة عندنا، لا عندكم.",
    b_infrastructure: k=>`جزء من التطبيق ليس جاهزًا بعد: ${k}`,
    b_image_provider: "لم يتم إعداد إنشاء الأيقونة والصور.",
    b_plan_cannot_authorize_cost: "هذا البناء أكبر مما هو مشمول لديكم.",
    mediaTitle: "الوسائط التي ستُنشأ أثناء البناء",
    mediaKinds: {"hero/brand visual":"صورة رئيسية","product icon":"أيقونة","media.image.generate":"صورة","media.video.generate":"فيديو","media.audio.tts":"تعليق صوتي","media.audio.music":"موسيقى"},
    mediaOptional: "اختياري",
    planReasons: {"cost class not included in plan":"بناء بهذا الحجم غير مشمول لديكم.","monthly credits exhausted":"نفد ما هو مشمول لديكم هذا الشهر.","paid-provider budget exhausted":"نفد مبلغ البناء لهذا الشهر."},
    b_qa_budget_denied: "ميزانية التجربة الأولية لا تسمح بهذا البناء. تحققوا من رصيد فحوصات التطوير أو جرّبوا طلبًا أصغر.",
    qaBudgetTitle: "ميزانية فحوصات التجربة الأولية — خاص",
    qaBudgetRemaining: "الرصيد الداخلي المقدَّر",
    qaBudgetLimit: "الحدّ المسموح به لبناء واحد",
    qaBudgetActual: "هذه سجلات التكلفة في 148AI؛ وليست أرصدة لدى شركات الذكاء الاصطناعي.",
    b_cost_quote_unknown: "جزء مما طلبتموه ليس له سعر بعد، ولذلك لا يمكن بدء البناء.",
    b_cost_quote_unavailable: "لم يصل عرض سعر مؤكَّد للبناء.",
    b_spec_not_approved: "قبل أن نبدأ البناء، يجب أن تؤكدوا أنني فهمت الطلب بشكل صحيح: اضغطوا على \"نعم، هذا صحيح\".",
    b_plan_not_verified: "الخطة ليست جاهزة بعد. أكّدوا أنني فهمت الطلب بشكل صحيح وسأُعدّها: اضغطوا على \"نعم، هذا صحيح\".",
    b_approval_state_unavailable: "لا يمكننا الآن التحقق مما إذا كنتم قد أكّدتم الطلب، ولذلك لن يبدأ البناء. المشكلة عندنا، لا عندكم. حاولوا مرة أخرى بعد بضع دقائق.",
    b_brief_stale: "تغيّر الطلب منذ أن أكّدتموه. أكّدوا الطلب كما هو الآن: اضغطوا على \"نعم، هذا صحيح\".",
    readinessBuilt: "انتهى البناء الأخير بنجاح",
    readinessNextBlocked: "بناء إضافي غير ممكن حاليًا",
    readinessReady: "يمكن طلب الموافقة على البناء",
    readinessBlocked: "لا يمكن بدء البناء حاليًا",
    readinessUnknown: "لم يتم فحص جاهزية المشروع بعد",
    readinessRunning: "بناء المشروع جارٍ",
    readinessDetails: "للتفاصيل",
    readinessBlockedHelp: l=>`لا يمكن بدء البناء بعد، وليس لدينا الآن تفسير دقيق للسبب. يمكنكم تغيير الطلب والمحاولة مرة أخرى: اضغطوا على "${l}".`,
    quoteMissingTitle: "ما ليس له سعر بعد:",
    quoteMissingHelp: l=>`إذا كان بإمكانكم الاستغناء عنه، احذفوه من الطلب وسنبني بدونه: اضغطوا على "${l}".`,
    quoteUnverified: "جزء مما طلبتموه ليس لدينا سعر له بعد، ولذلك لا يمكن بدء البناء.",
    unknownBlocker: "يلزم توضيح إضافي قبل بدء البناء.",
    k_database: "حفظ المعلومات",
    k_auth_session: "تسجيل الدخول والجلسات",
    k_object_storage: "تخزين الملفات",
    k_scheduled_http: "مهام مجدولة",
    k_outbound: "البريد الإلكتروني و webhooks",
    newChat: "محادثة جديدة · مشروع جديد",
    searchProjects: "البحث في المشاريع",
    canBuildTitle: "ما الذي يمكن بناؤه اليوم",
    noMatches: "لم يتم العثور على مشاريع",
    hideSidebar: "إخفاء الشريط الجانبي",
    showSidebar: "إظهار الشريط الجانبي",
    previewToggle: "المعاينة",
    expandPreview: "تكبير المعاينة",
    shrinkPreview: "تصغير المعاينة",
    hidePreview: "إغلاق المعاينة",
    resizePreview: "السحب لتغيير عرض المعاينة",
    send: "إرسال",
    charsLeft: n=>`تبقّى ${n} حرفًا في هذه الرسالة`,
    charsAtLimit: n=>`وصلت الرسالة إلى حدها الأقصى (${n} حرفًا) ولن يتّسع لمزيد من النص. يمكنكم إرسال الباقي في رسالة أخرى.`,
    loadEarlier: "تحميل الرسائل السابقة",
    loadingEarlier: "جارٍ تحميل الرسائل السابقة…",
    tokensNotMeasured: "لم يُقَس بالكامل",
    iconFromUploadedLogo: "ستُصنع أيقونة الموقع (للمتصفح وللتطبيق) من الشعار الذي رفعتموه.", iconFromBrandLogo: "ستُصنع أيقونة الموقع من شعار النشاط. الشعار ليس جاهزًا بعد، لذلك ستنتظر الأيقونة مرحلة الشعار.",
    logoLeftOutPre: "لم ننجح في إنشاء شعار يطابق ", logoLeftOutPost: "، لذلك بنينا الموقع بدونه. يمكنكم طلبه مرة أخرى في بناء جديد.",
    imagesLeftOut: "صور تُركت خارج الموقع", imageGameArtPre: "لم نضف صورة منفصلة لـ ", imageGameArtPost: " لأن فن اللعبة يُنشأ في مسار اللعبة نفسه.", imageGameCodePost: " لأن اللعبة تُرسم بالكود.", imageOverCapPre: "لم نضف صورة لـ ", imageOverCapPost: " لأن الموقع وصل إلى حد 50 صورة.", imageUnjudgeablePre: "لم ننشئ صورة لـ ", imageUnjudgeablePost: " لأنه لا يمكن التحقق من أنها تناسب الموضوع؛ يمكنكم صياغة الموضوع بوضوح أكبر في بناء جديد.",
    imageLeftOutPre: "لم ننجح في إنشاء صورة تطابق ", imageLeftOutPost: "، لذلك بنينا الموقع بدونها. يمكنكم طلبها مرة أخرى في بناء جديد.",
    legalQuestions: "أسئلة لمحاميك (لم تُفحص مقابل أي قانون)",
    chatPlaceholder: "اكتبوا ما تريدون بناءه أو تغييره…",
    you: "أنتم",
    assistant: "148AI",
    language: "اللغة",
    docTitle: "148AI · مساحة الإنشاء",
    aiFallback: "أُعِدّ هذا الرد وفق قواعد ثابتة، بدون ذكاء اصطناعي.",
    tab_req: "المتطلبات",
    tab_plan: "الخطة والتكلفة",
    tab_build: "البناء",
    tab_change: "تغيير",
    tab_versions: "النسخ",
    tab_details: "التفاصيل",
    tab_built: "المنتج",
    actShowPlan: "عرض الملخص والخطة والتكلفة",
    actApprove: "الموافقة وبدء البناء",
    actApproveSpec: "نعم، هذا صحيح",
    windowsTitle: "النوافذ في الموقع",
    windowsHint: "حدّدوا كل نافذة تريدونها في الموقع. النافذة غير المحدّدة لن تُبنى.",
    canonAck: "أوافق على البناء بدون التفاصيل الناقصة أعلاه (لن يتم اختلاقها، وسيُحذف الجزء الذي يعتمد عليها)",
    actConfirmMod: "إرسال التغيير للتنفيذ",
    delegateShort: "اختاروا لي",
    convNotReady: "المحادثة الذكية غير متاحة هنا بعد. الأسئلة الموجّهة تعمل كالمعتاد.",
    fallbackNote: "المحادثة الذكية غير متاحة هنا بعد، لذلك انتقلت إلى الأسئلة الموجّهة. تظهر في شاشة \"المتطلبات\" ويتم حفظها.",
    archTitle: "خطة العمل (أقسام ومهام)",
    feasibility: "إمكانية التنفيذ",
    layer: "مرحلة",
    f_FEASIBLE: "قابل للتنفيذ تقنيًا",
    f_FEASIBLE_WITH_CONSTRAINTS: "قابل للتنفيذ تقنيًا مع قيود",
    f_BLOCKED: "متعذّر حاليًا",
    f_UNSUPPORTED: "غير مدعوم بعد",
    f_UNKNOWN: "غير معروف",
    constraints: "قيود",
    ifNeeded: "عند الحاجة",
    tasksTitle: "تفاصيل تقنية: من يفعل ماذا",
    buildRunning: "البناء جارٍ",
    phaseQueued: "في الانتظار",
    phaseRecovering: "عاد إلى الانتظار بعد عطل",
    phaseCancelled: "أُلغي",
    interpreterNote: "تم التفسير وفق قواعد ثابتة (بدون ذكاء اصطناعي)",
    ts_SUCCEEDED: "اكتمل",
    ts_RUNNING: "جارٍ",
    ts_PENDING: "قيد الانتظار",
    ts_READY: "جاهز",
    ts_FAILED: "فشل",
    ts_BLOCKED: "متوقف",
    ts_CANCELLED: "لم يُنفَّذ",
    ts_REPAIRING: "قيد الإصلاح",
    ts_NOT_RECORDED: "لم يُسجَّل",
  },
};

// the platform's languages (the owner, 2026-11-22: "תוצאות בהרבה שפות"); each is named in its own script, sets the
// page direction, and formats dates and numbers. Arabic keeps Latin digits (ar-u-nu-latn), as the rest of the platform.
const LANGS = { he: { name: 'עברית', dir: 'rtl', locale: 'he-IL' }, en: { name: 'English', dir: 'ltr', locale: 'en-GB' },
                ar: { name: 'العربية', dir: 'rtl', locale: 'ar-u-nu-latn' } };
const locale = () => (LANGS[S.lang] || LANGS.he).locale;
T.he.errCodes.site_engine_not_configured = 'לא בנינו את האתר: חסרה אצלנו הגדרה של מנוע האתרים. זו תקלה שלנו ולא בבקשה שלכם, ולא נקנה שום דבר חדש. אפשר לנסות שוב אחרי שנתקן אותה.';
T.en.errCodes.site_engine_not_configured = 'We did not build the site: a setting of our website engine is missing. The fault is ours, not your request, and nothing new was bought. You can try again after we fix it.';
T.ar.errCodes.site_engine_not_configured = 'لم نبنِ الموقع: ينقص لدينا إعداد في محرّك المواقع. الخلل من جانبنا وليس في طلبكم، ولم يُشترَ أي شيء جديد. يمكنكم المحاولة مرة أخرى بعد أن نصلحه.';
T.he.modErrCodes.site_engine_not_configured = 'לא ביצענו את השינוי: חסרה אצלנו הגדרה של מנוע האתרים. זו תקלה שלנו ולא בבקשה שלכם.';
T.en.modErrCodes.site_engine_not_configured = 'We did not make the change: a setting of our website engine is missing. The fault is ours, not your request.';
T.ar.modErrCodes.site_engine_not_configured = 'لم ننفّذ التغيير: ينقص لدينا إعداد في محرّك المواقع. الخلل من جانبنا وليس في طلبكم.';
T.he.errCodes.site_request_not_read = 'לא התחלנו לבנות ולא נקנה כלום: הבקשה אושרה בלי שקראנו אותה עד הסוף. שלחו את הבקשה שוב בצ׳אט, כדי שנכין כרטיס חדש, ואשרו אותו.';
T.en.errCodes.site_request_not_read = 'We did not start building and nothing was bought: the request was approved before we had read it fully. Send the request again in the chat so we prepare a new card, and approve it.';
T.ar.errCodes.site_request_not_read = 'لم نبدأ البناء ولم يُشترَ أي شيء: تمت الموافقة على الطلب قبل أن نقرأه بالكامل. أرسلوا الطلب مرة أخرى في المحادثة لنجهّز بطاقة جديدة، ثم وافقوا عليها.';
const S = {
  lang: (l => (l in LANGS ? l : 'he'))(localStorage.getItem('148ai_lang') || 'he'),
  langPicked: false,      // a language picked while THIS project is open (the saved choice is the screen's language only; see convLangQuery)
  signedIn: false,
  me: null, projects: [], projectId: '',
  durable: false, plan: null, build: null, versions: [], previewId: null, preview: null,
  mod: null, timers: {}, resumeFromBuildId: null, resumeForProjectId: null,
};
/* photos and logo chosen in the chat (the owner, 2026-11-30): the words of the two cards */
Object.assign(T.he, {
  pkPhotosTitle: 'תמונות לאתר',
  pkPhotosIntro: 'לכל מקום באתר: לחצו "הציגו תמונות" ובחרו תמונה אמיתית מספריית Unsplash (חינם), או "דלגו, תייצרו לי תמונה". שם הצלם יופיע באתר.',
  pkSearchLabel: 'חיפוש חופשי (לא חובה)', pkSearchBtn: 'הציגו תמונות', pkSearchAgain: 'חיפוש מחדש',
  pkSearching: 'מחפשים תמונות…', pkNone: 'לא נמצאו תמונות. נסו מילים אחרות.',
  pkPhotoLegend: 'בחרו תמונה', pkPhotoUse: 'בחרתי את התמונה', pkPhotoSkip: 'דלגו, תייצרו לי תמונה',
  pkPhotoChosen: 'נבחרה תמונה מ-Unsplash.', pkPhotoGenerate: 'התמונה תיווצר עבורכם.', pkPhotoChange: 'לבחור תמונה אחרת',
  pkLogoTitle: 'לוגו לאתר',
  pkLogoNeedsName: 'כדי להציע לכם שלושה לוגואים צריך את שם העסק, בדיוק כמו שהוא. בלי לוגו, שם העסק יופיע באתר בכתב יפה.',
  pkLogoNameLabel: 'שם העסק', pkLogoNameSend: 'שמרו את השם', pkLogoNameEmpty: 'כתבו את שם העסק.',
  pkLogoIntro: 'אפשר להכין לכם שלוש הצעות לוגו, זולות ומהירות. אחרי שתבחרו אחת, נסיים רק אותה, והצבעים של האתר ייקחו ממנה.',
  pkLogoOffer: 'הציעו לי 3 לוגואים', pkLogoDecline: 'לא צריך, שם העסק בכתב יפה מספיק',
  pkLogoMaking: 'מכינים שלוש הצעות לוגו. זה לוקח כמה שניות…', pkLogoMakingOne: 'מכינים הצעה אחת מחודשת…',
  pkLogoFinishing: 'מסיימים את הלוגו שבחרתם…', pkLogoLoading: 'טוענים את ההצעות…',
  pkLogoLegend: 'בחרו לוגו', pkLogoUse: 'בחרתי את הלוגו',
  pkLogoChangeLabel: 'רוצים שינוי? תארו במילים, למשל: יותר עגול', pkLogoChangeBtn: 'הציעו שינוי',
  pkLogoChangeEmpty: 'כתבו מה לשנות.', pkLogoNoMore: 'נגמרו השינויים. אפשר לבחור אחת ההצעות.',
  pkLogoLeft: n => `נשארו ${n} שינויים`,
  pkLogoChosen: 'זה הלוגו שבחרתם. הצבעים של האתר נלקחים ממנו, והלוגו והאייקונים יתווספו לאתר.',
  pkLogoReconfirm: 'שימו לב: הלוגו צויר מחדש כווקטור ועשוי להיות שונה מעט מההצעה. כך הוא ייראה באתר.',
  pkLogoAnother: 'לבחור הצעה אחרת', pkLogoKeep: 'להשאיר את הלוגו',
  pkLogoDeclined: 'נשאר לוגו טקסטואלי: שם העסק בכתב יפה.', pkLogoReopen: 'בכל זאת, הציעו לי לוגו',
  pkLogoChosenAlt: 'הלוגו שנבחר',
  pkDir_minimal: 'מינימליסטי', pkDir_illustrated: 'מאויר', pkDir_classic: 'קלאסי',
  pkOptionAlt: (dir, font, n, total) => `הצעה ${n} מתוך ${total}: ${dir}, שם העסק בגופן ${font}`,
});
Object.assign(T.en, {
  pkPhotosTitle: 'Photos for the site',
  pkPhotosIntro: 'For each place on the site: press "Show photos" and pick a real photo from the free Unsplash library, or "Skip, create one for me". The photographer is credited on the site.',
  pkSearchLabel: 'Your own search words (optional)', pkSearchBtn: 'Show photos', pkSearchAgain: 'Search again',
  pkSearching: 'Searching for photos…', pkNone: 'No photos found. Try other words.',
  pkPhotoLegend: 'Choose a photo', pkPhotoUse: 'Use this photo', pkPhotoSkip: 'Skip, create one for me',
  pkPhotoChosen: 'An Unsplash photo is chosen.', pkPhotoGenerate: 'The photo will be created for you.', pkPhotoChange: 'Choose another photo',
  pkLogoTitle: 'A logo for the site',
  pkLogoNeedsName: 'To offer you three logos we need the business name, exactly as it is. Without a logo, the site shows the name in nice lettering.',
  pkLogoNameLabel: 'Business name', pkLogoNameSend: 'Save the name', pkLogoNameEmpty: 'Write the business name.',
  pkLogoIntro: 'We can make three quick, low-cost logo options. Once you choose one, only that one is finished, and the site takes its colours from it.',
  pkLogoOffer: 'Show me 3 logos', pkLogoDecline: 'No need, the name in nice lettering is enough',
  pkLogoMaking: 'Making three logo options. This takes a few seconds…', pkLogoMakingOne: 'Making one new option…',
  pkLogoFinishing: 'Finishing the logo you chose…', pkLogoLoading: 'Loading the options…',
  pkLogoLegend: 'Choose a logo', pkLogoUse: 'Use this logo',
  pkLogoChangeLabel: 'Want a change? Describe it, for example: rounder', pkLogoChangeBtn: 'Suggest a change',
  pkLogoChangeEmpty: 'Write what to change.', pkLogoNoMore: 'No more changes left. Choose one of the options.',
  pkLogoLeft: n => `${n} change${n === 1 ? '' : 's'} left`,
  pkLogoChosen: 'This is the logo you chose. The site takes its colours from it, and the logo and icons are added to the site.',
  pkLogoReconfirm: 'Note: the logo was redrawn as a vector and can differ slightly from the option. This is how it will look on the site.',
  pkLogoAnother: 'Choose another option', pkLogoKeep: 'Keep this logo',
  pkLogoDeclined: 'The site keeps a text logo: the name in nice lettering.', pkLogoReopen: 'Show me logo options anyway',
  pkLogoChosenAlt: 'The chosen logo',
  pkDir_minimal: 'Minimal', pkDir_illustrated: 'Illustrated', pkDir_classic: 'Classic',
  pkOptionAlt: (dir, font, n, total) => `Option ${n} of ${total}: ${dir}, the business name in ${font}`,
});
Object.assign(T.ar, {
  pkPhotosTitle: 'صور للموقع',
  pkPhotosIntro: 'اختاروا صورة حقيقية من Unsplash، أو دعونا ننشئ واحدة. يظهر اسم المصوّر في الموقع.',
  pkSearchLabel: 'كلمات بحث خاصة بكم (اختياري)', pkSearchBtn: 'اعرضوا الصور', pkSearchAgain: 'بحث من جديد',
  pkSearching: 'نبحث عن صور…', pkNone: 'لم نجد صورًا. جرّبوا كلمات أخرى.',
  pkPhotoLegend: 'اختاروا صورة', pkPhotoUse: 'اخترتُ هذه الصورة', pkPhotoSkip: 'تخطّوا، أنشئوا لي صورة',
  pkPhotoChosen: 'تم اختيار صورة من Unsplash.', pkPhotoGenerate: 'ستُنشأ الصورة لكم.', pkPhotoChange: 'اختاروا صورة أخرى',
  pkLogoTitle: 'شعار للموقع',
  pkLogoNeedsName: 'لنقترح عليكم ثلاثة شعارات نحتاج إلى اسم المصلحة كما هو. من دون شعار سيظهر الاسم في الموقع بخط جميل.',
  pkLogoNameLabel: 'اسم المصلحة', pkLogoNameSend: 'احفظوا الاسم', pkLogoNameEmpty: 'اكتبوا اسم المصلحة.',
  pkLogoIntro: 'يمكننا تجهيز ثلاثة اقتراحات للشعار بسرعة وبتكلفة قليلة. بعد أن تختاروا واحدًا نُنهي هذا الاقتراح فقط، ويأخذ الموقع ألوانه منه.',
  pkLogoOffer: 'اعرضوا عليّ 3 شعارات', pkLogoDecline: 'لا حاجة، اسم النشاط بخط جميل يكفي',
  pkLogoMaking: 'نجهّز ثلاثة اقتراحات للشعار. يستغرق ذلك بضع ثوانٍ…', pkLogoMakingOne: 'نجهّز اقتراحًا واحدًا جديدًا…',
  pkLogoFinishing: 'نُنهي الشعار الذي اخترتموه…', pkLogoLoading: 'نحمّل الاقتراحات…',
  pkLogoLegend: 'اختاروا شعارًا', pkLogoUse: 'اخترتُ هذا الشعار',
  pkLogoChangeLabel: 'تريدون تعديلًا؟ صِفوه بكلمات، مثلًا: أكثر استدارة', pkLogoChangeBtn: 'اقترحوا تعديلًا',
  pkLogoChangeEmpty: 'اكتبوا ما الذي تريدون تغييره.', pkLogoNoMore: 'انتهت التعديلات. اختاروا أحد الاقتراحات.',
  pkLogoLeft: n => `بقي ${n} من التعديلات`,
  pkLogoChosen: 'هذا هو الشعار الذي اخترتموه. يأخذ الموقع ألوانه منه، ويُضاف الشعار والأيقونات إلى الموقع.',
  pkLogoReconfirm: 'انتبهوا: أُعيد رسم الشعار كمتجه وقد يختلف قليلًا عن الاقتراح. هكذا سيظهر في الموقع.',
  pkLogoAnother: 'اختاروا اقتراحًا آخر', pkLogoKeep: 'أبقوا هذا الشعار',
  pkLogoDeclined: 'يبقى الشعار نصيًا: اسم النشاط بخط جميل.', pkLogoReopen: 'اعرضوا عليّ اقتراحات للشعار مع ذلك',
  pkLogoChosenAlt: 'الشعار المختار',
  pkDir_minimal: 'بسيط', pkDir_illustrated: 'مرسوم', pkDir_classic: 'كلاسيكي',
  pkOptionAlt: (dir, font, n, total) => `الاقتراح ${n} من ${total}: ${dir}، اسم النشاط بخط ${font}`,
});

Object.assign(T.he, { heroTitle:'הדמות שלך, לפני הבנייה', heroAsk:'הצג את הדמות המצוירת', heroWorking:'מצייר את הדמות…', heroCost:'עלות התמונה (מקסימום מצוטט)', heroApprove:'אשר את הדמות',
  heroApproved:'הדמות אושרה. הבנייה תשתמש בה ולא תשלם עליה שוב.', heroReject:'לא מתאים, בלי דמות מהתמונה', heroRejected:'נדחתה. הבנייה לא תיצור דמות מהתמונה הזו.', heroReused:'התמונה כבר נשמרה, בלי עלות נוספת.',
  heroAlt:'הדמות המצוירת שנוצרה מהתמונה', heroFail:'לא נוצרה דמות:' });
Object.assign(T.he, { consentYours:'התשובה שלכם לגבי התמונה:', consentChange:'שינוי התשובה', consentNone:'התמונה וכל מה שצויר ממנה לא ייכנסו למשחק.', consentThenBuild:'אחרי התשובה, לחצו שוב על אישור הבנייה.', consentStopped:'הבנייה שרצה עם התמונה נעצרת, כי התשובה החדשה לא מרשה אותה.', consentNotStopped:'התשובה נשמרה, אבל לא הצלחנו לעצור את הבנייה שרצה עם התמונה. עצרו אותה במסך הבנייה.', consentWillStop:'יש בנייה שרצה עכשיו. תשובה שמרשה פחות מהתשובה הקודמת תעצור אותה.' });
Object.assign(T.en, { consentYours:'Your answer about the photo:', consentChange:'Change the answer', consentNone:'The photo and everything drawn from it stay out of the game.', consentThenBuild:'After you answer, press the build approval again.', consentStopped:'The build that runs with this photo is being stopped, because the new answer does not allow it.', consentNotStopped:'The answer was kept, but the build that runs with this photo could not be stopped. Stop it on the build screen.', consentWillStop:'A build is running now. An answer that allows less than the one before stops it.' });
Object.assign(T.ar, { consentYours:'إجابتكم بشأن الصورة:', consentChange:'تغيير الإجابة', consentNone:'لن تدخل الصورة ولا أي شيء رُسم منها إلى اللعبة.', consentThenBuild:'بعد الإجابة، اضغطوا مرة أخرى على اعتماد البناء.', consentStopped:'يتم إيقاف البناء الجاري بهذه الصورة، لأن الإجابة الجديدة لا تسمح به.', consentNotStopped:'حُفظت الإجابة، لكن تعذّر إيقاف البناء الجاري بهذه الصورة. أوقفوه من شاشة البناء.', consentWillStop:'هناك بناء جارٍ الآن. الإجابة التي تسمح بأقل من الإجابة السابقة توقفه.' });
Object.assign(T.en, { heroTitle:'Your character, before the build', heroAsk:'Show the cartoon character', heroWorking:'Drawing the character…', heroCost:'Picture cost (quoted maximum)', heroApprove:'Approve the character',
  heroApproved:'Approved. The build uses it and does not pay for it again.', heroReject:'Not right, no character from this photo', heroRejected:'Rejected. The build will make no character from this photo.', heroReused:'Already kept for this photo, no extra cost.',
  heroAlt:'The cartoon character made from the photo', heroFail:'No character was made:' });
Object.assign(T.ar, { heroTitle:'شخصيتك قبل البناء', heroAsk:'اعرض الشخصية الكرتونية', heroWorking:'جارٍ رسم الشخصية…', heroCost:'تكلفة الصورة (الحد الأقصى المقتبس)', heroApprove:'اعتمد الشخصية',
  heroApproved:'تم الاعتماد. سيستخدمها البناء ولن يدفع ثمنها مرة أخرى.', heroReject:'غير مناسبة، بدون شخصية من هذه الصورة', heroRejected:'رُفضت. لن يصنع البناء شخصية من هذه الصورة.', heroReused:'محفوظة مسبقًا لهذه الصورة، بدون تكلفة إضافية.',
  heroAlt:'الشخصية الكرتونية المصنوعة من الصورة', heroFail:'لم تُنشأ شخصية:' });

Object.assign(T.he, { actRetryBuild:'לנסות לבנות שוב', stillMissing:'כדי להמשיך חסר עוד', stillMissingNone:'כדי להמשיך חסרה עוד תשובה אחת בשיחה.', actDescribeInstead:'לתאר אתר או אפליקציה במקום', describeWebStart:'אני רוצה אתר ש', openRequirements:'לבחירה במסך "דרישות"', updateDraft:'עדכן את התוכנית', editAll:'עריכת הבקשה', minimizeContext:'סגירה',
  colourExample:'למשל: ורוד עדין עם שמנת וזהב', fontSample:'כך ייראה הטקסט באתר שלכם', fontUnavailable:'הדוגמה עדיין לא נטענה',
  guidedMode:'מצב שאלון מובנה — שיחת AI אינה פעילה כרגע', aiMode:'מצב שיחת AI מוגדר — הזמינות תלויה בספק ובתקציב', draftNote:'אפשר לשנות כמה פרטים. רק ״עדכן״ יחיל את השינויים.',
  aiFallback:'התשובה הזו נבנתה מכללים קבועים, בלי מודל בינה מלאכותית.',
  attachmentSchema:'צירוף תמונות עוד לא זמין כאן. התמונה והטקסט נשמרו כאן לניסיון חוזר.' });
T.he.fewPictures = 'נמסרו {k} תמונות מתוך {n} שתוכננו.';
T.he.failKeepsPictures = 'מה שכבר נוצר ונקנה נשמר, ובניסיון חוזר לא ישולם עליו שוב.';
T.en.fewPictures = '{k} of the {n} planned pictures were delivered.';
T.en.failKeepsPictures = 'What was already made and bought is kept, and trying again does not pay for it again.';
T.ar.fewPictures = 'تم تسليم {k} من أصل {n} صور مخططة.';
T.ar.failKeepsPictures = 'ما تم إنشاؤه وشراؤه محفوظ، ولن يُدفع ثمنه مرة أخرى عند إعادة المحاولة.';
Object.assign(T.en, { actRetryBuild:'Try building again', stillMissing:'Still missing before we continue', stillMissingNone:'One more answer is needed in the chat before we continue.', actDescribeInstead:'Describe a site or app instead', describeWebStart:'I want a site that ', openRequirements:'Choose in the "Requirements" tab', updateDraft:'Update the plan', editAll:'Edit requirements', minimizeContext:'Close',
  colourExample:'For example: soft pink with cream and gold', fontSample:'This is how your website text will look', fontUnavailable:'Preview has not loaded yet',
  guidedMode:'Guided questionnaire — AI conversation is not active right now', aiMode:'AI conversation configured — availability depends on provider and budget', draftNote:'Change as many details as you like. Only Update applies the changes.',
  attachmentSchema:'Image attachments need database migration 038 on this deployment. Your image and text remain here for retry.' });
// warehouse 128: the two answers to a draft read from the customer's file (nothing is built before one of them)
// An approval that already started a build is shown as done, never offered again (the owner, 2026-12-28, a built game whose chat still said "approve and start building").
Object.assign(T.he, { approvalDone:'✓ כבר אושר, הבנייה התחילה' });
Object.assign(T.en, { approvalDone:'✓ Already approved, the build has started' });
Object.assign(T.ar, { approvalDone:'✓ تمت الموافقة، وبدأ البناء' });
// The server's record (GET builds/latest): the newest approval consumed by a build that is queued, running or ready. A build that failed or was stopped after that gives the button back.
function usedApproval() {
  const u = S.usedApproval;
  return u && !(S.build && S.build.id === u.build_id && ['failed', 'cancelled'].includes(String(S.build.status).toLowerCase())) ? u : null;
}
Object.assign(T.he, { actApproveReading:'נכון, להשתמש בזה', actDiscardReading:'לא נכון, לבטל' });
Object.assign(T.en, { actApproveReading:'Correct, use it', actDiscardReading:'Not right, discard it' });
Object.assign(T.ar, { actApproveReading:'صحيح، استخدام هذا', actDiscardReading:'غير صحيح، إلغاء هذا' });
// the status line while a reply is prepared (E06, 2026-12-24): what is happening now, never words of the reply
Object.assign(T.he, { chatStSending:'שולח…', chatStWaiting:'ממתין לתשובה…', chatStReceived:'ההודעה התקבלה. מכין תשובה…', chatStQueued:'ההודעה התקבלה. ממתינה בתור…',
  chatStAnswering:'קורא את ההודעה וכותב תשובה…', chatStPreparing:'מסיים להכין את התשובה…', chatStRetrying:'החיבור נותק. מנסה שוב…' });
Object.assign(T.en, { chatStSending:'Sending…', chatStWaiting:'Waiting for the reply…', chatStReceived:'Message received. Preparing a reply…', chatStQueued:'Message received. Waiting in line…',
  chatStAnswering:'Reading your message and writing a reply…', chatStPreparing:'Finishing the reply…', chatStRetrying:'The connection dropped. Trying again…' });
Object.assign(T.ar, { chatStSending:'جارٍ الإرسال…', chatStWaiting:'في انتظار الرد…', chatStReceived:'وصلت الرسالة. جارٍ إعداد الرد…', chatStQueued:'وصلت الرسالة. في انتظار الدور…',
  chatStAnswering:'جارٍ قراءة رسالتك وكتابة الرد…', chatStPreparing:'جارٍ إنهاء إعداد الرد…', chatStRetrying:'انقطع الاتصال. جارٍ المحاولة مرة أخرى…' });
// the owner, 2026-12-11: a click on "כן, זה נכון" while the previous message was still being answered did nothing and said nothing
Object.assign(T.he, { chatStillAnswering:'רגע, אני עוד עונה על ההודעה הקודמת. נסו שוב בעוד כמה שניות.' });
Object.assign(T.en, { chatStillAnswering:'One moment, I am still answering the previous message. Try again in a few seconds.' });
Object.assign(T.ar, { chatStillAnswering:'لحظة، ما زلت أردّ على الرسالة السابقة. حاولوا مرة أخرى بعد بضع ثوانٍ.' });
// while a message waits for its answer (up to 100 s) the screen says so (2026-12-25)
Object.assign(T.he, { chatAnswering:'עונה...' });
Object.assign(T.en, { chatAnswering:'Answering...' });
Object.assign(T.ar, { chatAnswering:'أكتب الرد...' });
// speaking instead of typing (the owner, 2026-12-23): the words of the microphone
Object.assign(T.he, { voiceButton:'הכתבה בקול', voiceListening:'מקליט. לחצו שוב על המיקרופון כדי לעצור.', voiceEnded:'ההקלטה נעצרה. לחצו על המיקרופון כדי להמשיך.',
  voicePrivacy:'את הזיהוי עושה הדפדפן, והקול עשוי להישלח ליצרן הדפדפן, למשל Apple או Google. אנחנו לא שומרים את הקול; טיוטה שלא נשלחה נשמרת במכשיר הזה.',
  voiceErrDenied:'אין הרשאה למיקרופון. אפשר לאשר אותה בהגדרות הדפדפן לאתר הזה.', voiceErrService:'הדפדפן הזה לא יודע להפוך דיבור לטקסט. באייפון: הקישו על תיבת הכתיבה, ואז על המיקרופון שבמקלדת של האייפון, ודברו.',
  voiceErrSilence:'לא שמעתי כלום. לחצו על המיקרופון ודברו.', voiceErrNoMic:'לא נמצא מיקרופון.', voiceErrNetwork:'זיהוי הדיבור לא התחבר לרשת. נסו שוב.',
  voiceErrLang:'הדפדפן לא מזהה דיבור בשפה הזאת.', voiceErrStart:'ההקלטה לא התחילה. נסו שוב.', voiceErrNoAnswer:'המיקרופון לא הגיב. נסו שוב, או הקלידו.',
  voiceErrOther:'זיהוי הדיבור נכשל. נסו שוב, או הקלידו.', voiceErrBusy:'ההודעה עדיין נשלחת. אפשר להקליט שוב כשתגיע תשובה.', voiceErrLimit:'הגעתם לאורך המרבי של הודעה, וההקלטה נעצרה.',
  voicePrivacyServer:'ההקלטה נשלחת אלינו, ל-148AI, ומשם ל-OpenAI, שהופכת אותה לטקסט. אנחנו לא שומרים אותה: היא נמחקת אחרי התמלול. טיוטה שלא נשלחה נשמרת במכשיר הזה.',
  voiceAsking:'מחכה לאישור להשתמש במיקרופון.',
  voiceTranscribing:'מתמלל. המילים יופיעו בתיבה.',
  voiceDone:'המילים בתיבה. בדקו אותן ושלחו.',
  voiceBound:'הגעתם לאורך המרבי של הקלטה. מתמלל את מה שנאמר.',
  voiceReady:'התמלול מוכן, והטקסט בתיבה השתנה בינתיים.',
  voiceAdd:'הוספת המילים',
  voiceAgain:'ניסיון נוסף',
  voiceErrSend:'התמלול לא הצליח. ההקלטה עדיין כאן: אפשר לשלוח אותה שוב בלי לדבר שוב.',
  voiceErrOff:'התמלול לא זמין כרגע. ההקלטה עדיין כאן: אפשר לנסות שוב.',
  voiceErrCap:'נגמר התקציב לתמלול בפרויקט הזה. אפשר להקליד.',
  voiceErrDay:'נגמר התקציב היומי. ההקלטה עדיין כאן: אפשר לנסות שוב מאוחר יותר.',
  voiceCancel:'ביטול',
  voiceStopped:'התמלול נעצר. ההקלטה עדיין כאן.',
  voiceErrEarly:'עצרתם לפני שההקלטה התחילה. לחצו על המיקרופון ודברו.',
  voiceErrWaiting:'יש כאן הקלטה שעוד לא תומללה. אפשר לנסות שוב, או ללחוץ שוב על המיקרופון ולהקליט במקומה.',
  voiceErrLost:'ההקלטה לא נשמרה. לחצו על המיקרופון ודברו שוב.',
  voiceErrBig:'ההקלטה גדולה מדי לשליחה. הקליטו קטע קצר יותר.',
  voiceErrFormat:'אי אפשר לתמלל את סוג ההקלטה של הדפדפן הזה. אפשר להקליד.' });
Object.assign(T.en, { voiceButton:'Speak instead of typing', voiceListening:'Recording. Tap the microphone again to stop.', voiceEnded:'Recording stopped. Tap the microphone to continue.',
  voicePrivacy:'Your browser does the recognition and may send the audio to its maker, for example Apple or Google. We do not keep the audio; an unsent draft is kept on this device.',
  voiceErrDenied:'Microphone permission was refused. You can allow it for this site in the browser settings.', voiceErrService:'This browser cannot turn speech into text. On iPhone: tap the text box, then the microphone on the iPhone keyboard, and speak.',
  voiceErrSilence:'I did not hear anything. Tap the microphone and speak.', voiceErrNoMic:'No microphone was found.', voiceErrNetwork:'Speech recognition could not reach the network. Try again.',
  voiceErrLang:'This browser does not recognise speech in this language.', voiceErrStart:'Recording did not start. Try again.', voiceErrNoAnswer:'The microphone did not respond. Try again, or type.',
  voiceErrOther:'Speech recognition failed. Try again, or type.', voiceErrBusy:'Your message is still being sent. You can record again when the answer arrives.', voiceErrLimit:'You reached the longest message allowed, so recording stopped.',
  voicePrivacyServer:'The recording goes to our server and from there to OpenAI, which turns it into text. We do not keep it: it is deleted after transcription. An unsent draft is kept on this device.',
  voiceAsking:'Waiting for permission to use the microphone.',
  voiceTranscribing:'Transcribing. The words will appear in the box.',
  voiceDone:'The words are in the box. Check them and send.',
  voiceBound:'You reached the longest recording allowed. Transcribing what you said.',
  voiceReady:'The words are ready, and the text in the box has changed since.',
  voiceAdd:'Add the words',
  voiceAgain:'Try again',
  voiceErrSend:'Transcription failed. The recording is still here: you can send it again without speaking again.',
  voiceErrOff:'Transcription is not available right now. The recording is still here: you can try again.',
  voiceErrCap:'The transcription budget of this project is used up. You can type.',
  voiceErrDay:'The daily budget is used up. The recording is still here: you can try again later.',
  voiceCancel:'Cancel',
  voiceStopped:'Transcription stopped. The recording is still here.',
  voiceErrEarly:'You stopped before the recording started. Tap the microphone and speak.',
  voiceErrWaiting:'A recording here is not transcribed yet. Try again, or tap the microphone once more to record in its place.',
  voiceErrLost:'The recording was not kept. Tap the microphone and speak again.',
  voiceErrBig:'The recording is too large to send. Record a shorter part.',
  voiceErrFormat:'This browser records in a format that cannot be transcribed. You can type.' });
Object.assign(T.ar, { voiceButton:'التحدث بدل الكتابة', voiceListening:'جارٍ التسجيل. اضغطوا على الميكروفون مرة أخرى للإيقاف.', voiceEnded:'توقف التسجيل. اضغطوا على الميكروفون للمتابعة.',
  voicePrivacy:'المتصفح هو الذي يتعرّف على الكلام، وقد يُرسل الصوت إلى الشركة المطوِّرة له، مثل Apple أو Google. نحن لا نحتفظ بالصوت؛ وتبقى المسودة غير المرسلة على هذا الجهاز.',
  voiceErrDenied:'لا يوجد إذن لاستخدام الميكروفون. يمكن منحه لهذا الموقع من إعدادات المتصفح.', voiceErrService:'هذا المتصفح لا يستطيع تحويل الكلام إلى نص. في آيفون: اضغطوا على مربع الكتابة، ثم على الميكروفون في لوحة مفاتيح الآيفون، وتحدثوا.',
  voiceErrSilence:'لم أسمع شيئا. اضغطوا على الميكروفون وتحدثوا.', voiceErrNoMic:'لم يتم العثور على ميكروفون.', voiceErrNetwork:'تعذر اتصال التعرّف على الكلام بالشبكة. حاولوا مرة أخرى.',
  voiceErrLang:'المتصفح لا يتعرّف على الكلام بهذه اللغة.', voiceErrStart:'لم يبدأ التسجيل. حاولوا مرة أخرى.', voiceErrNoAnswer:'الميكروفون لم يستجب. حاولوا مرة أخرى أو اكتبوا.',
  voiceErrOther:'فشل التعرّف على الكلام. حاولوا مرة أخرى أو اكتبوا.', voiceErrBusy:'الرسالة ما زالت قيد الإرسال. يمكنكم التسجيل بعد وصول الرد.', voiceErrLimit:'وصلتم إلى أقصى طول للرسالة، فتوقف التسجيل.',
  voicePrivacyServer:'يُرسل التسجيل إلى خادمنا ومنه إلى OpenAI التي تحوّله إلى نص. نحن لا نحتفظ به: يُحذف بعد التحويل. وتبقى المسودة غير المرسلة على هذا الجهاز.',
  voiceAsking:'بانتظار الإذن باستخدام الميكروفون.',
  voiceTranscribing:'جارٍ تحويل الكلام إلى نص. ستظهر الكلمات في المربع.',
  voiceDone:'الكلمات في المربع. راجعوها ثم أرسلوا.',
  voiceBound:'وصلتم إلى أقصى طول للتسجيل. جارٍ تحويل ما قلتموه إلى نص.',
  voiceReady:'الكلمات جاهزة، وقد تغيّر النص في المربع في هذه الأثناء.',
  voiceAdd:'إضافة الكلمات',
  voiceAgain:'محاولة أخرى',
  voiceErrSend:'فشل تحويل الكلام إلى نص. التسجيل ما زال هنا: يمكنكم إرساله مرة أخرى دون التحدث من جديد.',
  voiceErrOff:'تحويل الكلام إلى نص غير متاح الآن. التسجيل ما زال هنا: يمكنكم المحاولة مرة أخرى.',
  voiceErrCap:'انتهت ميزانية تحويل الكلام إلى نص في هذا المشروع. يمكنكم الكتابة.',
  voiceErrDay:'انتهت الميزانية اليومية. التسجيل ما زال هنا: يمكنكم المحاولة لاحقا.',
  voiceCancel:'إلغاء',
  voiceStopped:'توقف تحويل الكلام إلى نص. التسجيل ما زال هنا.',
  voiceErrEarly:'توقفتم قبل أن يبدأ التسجيل. اضغطوا على الميكروفون وتحدثوا.',
  voiceErrWaiting:'يوجد هنا تسجيل لم يُحوَّل إلى نص بعد. حاولوا مرة أخرى، أو اضغطوا على الميكروفون ثانية للتسجيل بدلا منه.',
  voiceErrLost:'لم يُحفظ التسجيل. اضغطوا على الميكروفون وتحدثوا مرة أخرى.',
  voiceErrBig:'التسجيل أكبر من أن يُرسل. سجّلوا مقطعا أقصر.',
  voiceErrFormat:'لا يمكن تحويل صيغة التسجيل في هذا المتصفح إلى نص. يمكنكم الكتابة.' });
// warehouse 132: what a finding of the feasibility gate says when the server sent no words for it (an older server), and the
// two sentences around the findings. The server's own words (omni_prod/planning/feasibility_words.py) are shown when they exist.
Object.assign(T.he, { findingGeneralWhat:'יש משהו בבקשה שאי אפשר לבנות כרגע', findingGeneralWhy:'לכן הבנייה לא יכולה להתחיל',
  findingGeneralNext:'כתבו לי כאן מה חשוב לכם, ונחפש דרך אחרת', buildNotStarted:'הבנייה לא התחילה: ',
  requirementsInvalid:'יש להשלים או לתקן פרטים בבקשה.' });
Object.assign(T.en, { findingGeneralWhat:'Something in the request cannot be built right now', findingGeneralWhy:'so the build cannot start',
  findingGeneralNext:'Write to me here what matters most to you and we will look for another way', buildNotStarted:'The build did not start: ',
  requirementsInvalid:'Complete or correct the details of the request.' });
Object.assign(T.ar, { findingGeneralWhat:'هناك أمر في الطلب لا يمكن بناؤه حاليا', findingGeneralWhy:'ولذلك لا يمكن أن يبدأ البناء',
  findingGeneralNext:'اكتبوا لي هنا ما الأهم بالنسبة لكم وسنبحث عن طريقة أخرى', buildNotStarted:'لم يبدأ البناء: ',
  requirementsInvalid:'يرجى استكمال تفاصيل الطلب أو تصحيحها.' });
// warehouse 124: the build card (the sketch card's component, fed by a real build), the screenshot upload and its fix
Object.assign(T.he, { buildCardTitle:'האתר שנבנה', buildCardId:'מספר בנייה', buildFrameTitle:'האתר שנבנה, כמו שהוא נראה עכשיו',
  shotUploadLabel:'צילמתם משהו שלא נראה נכון? העלו כאן את הצילום', shotWidth: n => `רוחב החלון שיישמר עם הצילום: ${n}`,
  shotNote:'הצילום הוא רק מצביע: הוא לא בונה את האתר מחדש. מתוקן רק הרכיב שבו יש בעיה, ורק אחרי האישור שלכם.',
  shotSending:'קוראים את הצילום…', shotSent:'צירפתי צילום מסך של האתר', shotBadFile:'זה לא תמונה שאפשר לקרוא. אפשר להעלות PNG, JPEG או WebP עד 3MB.',
  shotOldVersion:'התיקון הזה נמצא לגרסה קודמת של האתר, ולכן אי אפשר ליישם אותו על הגרסה הנוכחית. צלמו שוב את הגרסה הנוכחית.',
  shotFixFollowup:'תיקון לפי הצילום שהעליתם' });
Object.assign(T.en, { buildCardTitle:'The site we built', buildCardId:'Build number', buildFrameTitle:'The site we built, as it looks now',
  shotUploadLabel:'Took a screenshot of something that looks wrong? Upload it here', shotWidth: n => `Window width saved with the screenshot: ${n}`,
  shotNote:'The screenshot is only a pointer: it does not rebuild the site. Only the element with the problem is fixed, and only after you approve.',
  shotSending:'Reading the screenshot…', shotSent:'I attached a screenshot of the site', shotBadFile:'That is not an image we can read. You can upload PNG, JPEG or WebP up to 3MB.',
  shotOldVersion:'This fix was made for an earlier version of the site, so it cannot be applied to the current one. Take a new screenshot of the current version.',
  shotFixFollowup:'Fix from the screenshot you uploaded' });
Object.assign(T.ar, { buildCardTitle:'الموقع الذي بُني', buildCardId:'رقم البناء', buildFrameTitle:'الموقع الذي بُني، كما يظهر الآن',
  shotUploadLabel:'التقطتم شيئا لا يبدو صحيحا؟ ارفعوا اللقطة هنا', shotWidth: n => `عرض النافذة الذي سيُحفظ مع اللقطة: ${n}`,
  shotNote:'اللقطة مجرد مؤشر: لا تعيد بناء الموقع. يُصلَح فقط العنصر الذي فيه المشكلة، وبعد موافقتكم فقط.',
  shotSending:'نقرأ اللقطة…', shotSent:'أرفقت لقطة شاشة للموقع', shotBadFile:'هذه ليست صورة يمكن قراءتها. يمكنكم رفع PNG أو JPEG أو WebP حتى 3MB.',
  shotOldVersion:'هذا الإصلاح أُعدّ لنسخة سابقة من الموقع، ولذلك لا يمكن تطبيقه على النسخة الحالية. التقطوا لقطة جديدة للنسخة الحالية.',
  shotFixFollowup:'إصلاح حسب اللقطة التي رفعتموها' });

Object.assign(T.he, { buildSuperseded:'בנייה חדשה יותר הצליחה.' });
Object.assign(T.en, { buildSuperseded:'A newer build succeeded.' });
Object.assign(T.ar, { buildSuperseded:'نجح بناء أحدث.' });
Object.assign(T.he, {
  workspaceHero: 'מה תרצו ליצור היום?',
  workspaceLead: 'אתרים ואפליקציות מתחילים בשיחה. מאשרים את התוכנית, רואים את התוצאה ומשנים מה שצריך.',
  workspaceCards: 'דרישות, תוכנית ובנייה', workspaceEdit: 'עריכה וסימון', workspaceVersion: 'גרסה שמורה',
  workspaceCost: 'מחיר מוערך',
  workspaceWait: 'ממתין לאישור', workspaceDraft: 'טיוטה',
  workspaceNavigation: 'סביבת העבודה', allProjects: 'כל הפרויקטים', recentProjects: 'אחרונים',
  workspaceTemplates: 'תבניות', workspaceDomains: 'דומיינים', workspaceSettings: 'הגדרות',
  workspaceStatusFilter: 'מצב הפרויקט', workspaceAllStates: 'כל המצבים',
  workspaceStates: { none: 'עוד לא נבנה', unknown: 'מצב לא זמין', building: 'בבנייה', ready: 'נבנה', failed: 'נכשל', cancelled: 'בוטל' },
  selectProjects: 'בחירה', selectDone: 'סיום בחירה', selectAllShown: 'לבחור את כל מה שמוצג', deleteSelected: 'מחיקה ({n} נבחרו)',
  deleteRow: 'מחיקה', deleteNamed: 'מחיקת הפרויקט "{t}"', confirmOne: 'למחוק פרויקט אחד?', confirmMany: 'למחוק {n} פרויקטים?',
  confirmMore: 'ועוד {n}', confirmHidden: '{n} מהנבחרים לא מוצגים כרגע בגלל החיפוש או הסינון.', confirmGone: 'מה שנמחק יוסר מהרשימה.',
  confirmSite: 'אם פרסמתם אתר מפרויקט כזה, האתר יפסיק לעבוד. גם קישור תצוגה ששיתפתם ייסגר.', confirmUndo: 'מיד אחרי המחיקה אפשר ללחוץ על "ביטול".', keepProjects: 'לא, להשאיר',
  confirmDeleteYes: 'כן, למחוק', deletingProjects: 'מוחקים…', deletedOne: 'פרויקט אחד נמחק.', deletedMany: '{n} פרויקטים נמחקו.',
  notDeleted: 'לא נמחקו: {list}', deleteBusy: 'עוד בבנייה, אפשר למחוק כשתסתיים', undoDelete: 'ביטול', restoring: 'מחזירים…',
  restoredProjects: 'הוחזרו: {n}. אתר שפורסם צריך לפרסם מחדש.', notRestored: 'לא הוחזרו: {list}',
  unconfirmed: 'לא הצלחנו לוודא מה קרה ל: {list}. רעננו את הדף ובדקו.',
  workspaceDomainsNote: 'אפשר לפתוח תצוגה פרטית ולהוריד את התוצר. חיבור דומיין ציבורי יופיע כשהאפשרות תהיה זמינה.',
  workspaceTemplateList: [
    ['אתר לעסק', 'אני רוצה אתר לעסק שלי עם תיאור השירותים ודרך נוחה לפנות אליי מהנייד.'],
    ['דף נחיתה', 'אני רוצה דף נחיתה שמציג את ההצעה ומאפשר להשאיר פרטים.'],
    ['קטלוג', 'אני רוצה קטלוג ברור עם קטגוריות, תמונות ודרך לשאול על מוצר.'],
  ],
});
Object.assign(T.en, {
  workspaceHero: 'What will you create today?',
  workspaceLead: 'Start a site or an app in a chat. Approve the plan, preview the result, and refine it.',
  workspaceCards: 'Requirements, plan and build', workspaceEdit: 'Edit & annotate', workspaceVersion: 'Saved version',
  workspaceCost: 'Estimated price',
  workspaceWait: 'Awaiting approval', workspaceDraft: 'Draft',
  workspaceNavigation: 'Workspace', allProjects: 'All projects', recentProjects: 'Recent projects',
  workspaceTemplates: 'Templates', workspaceDomains: 'Domains', workspaceSettings: 'Settings',
  workspaceStatusFilter: 'Project status', workspaceAllStates: 'All statuses',
  workspaceStates: { none: 'No build yet', unknown: 'Status unavailable', building: 'Building', ready: 'Built', failed: 'Failed', cancelled: 'Cancelled' },
  selectProjects: 'Select', selectDone: 'Done selecting', selectAllShown: 'Select all that are shown', deleteSelected: 'Delete ({n} selected)',
  deleteRow: 'Delete', deleteNamed: 'Delete the project "{t}"', confirmOne: 'Delete 1 project?', confirmMany: 'Delete {n} projects?',
  confirmMore: 'and {n} more', confirmHidden: '{n} of the selected are hidden by the search or the filter right now.', confirmGone: 'What you delete leaves your list.',
  confirmSite: 'A site you published from it stops working. A preview link you shared is closed too.', confirmUndo: 'Right after deleting you can press "Undo".', keepProjects: 'No, keep them',
  confirmDeleteYes: 'Yes, delete', deletingProjects: 'Deleting…', deletedOne: '1 project deleted.', deletedMany: '{n} projects deleted.',
  notDeleted: 'Not deleted: {list}', deleteBusy: 'Still building. You can delete it when it finishes', undoDelete: 'Undo', restoring: 'Bringing back…',
  restoredProjects: 'Brought back: {n}. A published site has to be published again.', notRestored: 'Not brought back: {list}',
  unconfirmed: 'We could not check what happened to: {list}. Reload the page to see.',
  workspaceDomainsNote: 'Open a private preview or download your work. Custom domains will appear here when available.',
  workspaceTemplateList: [
    ['Business website', 'I want a website for my business that explains my services and makes it easy to reach me from a phone.'],
    ['Landing page', 'I want a landing page that explains the offer and lets visitors leave their contact details.'],
    ['Catalogue', 'I want a catalogue with categories, photos and a way to ask about a product.'],
  ],
});
// Arabic for the workspace blocks above (2026-11-22, translated and independently reviewed)
Object.assign(T.ar, {
  actRetryBuild: "محاولة البناء مرة أخرى",
  stillMissing: "للمتابعة، ما زال ينقص",
  stillMissingNone: "للمتابعة، ما زالت تنقص إجابة واحدة في المحادثة.",
  actDescribeInstead: "صِفوا موقعًا أو تطبيقًا بدلًا من ذلك",
  describeWebStart: "أريد موقعًا ",
  openRequirements: "للاختيار في شاشة \"المتطلبات\"",
  updateDraft: "تحديث الخطة",
  editAll: "تعديل الطلب",
  minimizeContext: "إغلاق",
  colourExample: "مثلًا: وردي هادئ مع الكريمي والذهبي",
  fontSample: "هكذا سيبدو النص في موقعكم",
  fontUnavailable: "لم يُحمَّل المثال بعد",
  guidedMode: "وضع الاستبيان الموجَّه — محادثة الذكاء الاصطناعي غير مفعّلة حاليًا",
  aiMode: "تم إعداد وضع محادثة الذكاء الاصطناعي — يعتمد التوفر على الخدمة والميزانية",
  draftNote: "يمكنكم تغيير ما تريدون من التفاصيل. «تحديث» وحده يطبّق التغييرات.",
  attachmentSchema: "إرفاق الصور غير متاح هنا بعد. حُفظت الصورة والنص هنا لتعيدوا المحاولة.",
  workspaceHero: "ماذا تريدون أن تُنشئوا اليوم؟",
  workspaceLead: "المواقع والتطبيقات تبدأ بمحادثة. توافقون على الخطة، وترون النتيجة، وتغيّرون ما يلزم.",
  workspaceCards: "المتطلبات والخطة والبناء",
  workspaceEdit: "التعديل ووضع العلامات",
  workspaceVersion: "نسخة محفوظة",
  workspaceCost: "السعر التقديري",
  workspaceWait: "بانتظار الموافقة",
  workspaceDraft: "مسودة",
  workspaceNavigation: "مساحة العمل",
  allProjects: "كل المشاريع",
  recentProjects: "الأحدث",
  workspaceTemplates: "القوالب",
  workspaceDomains: "أسماء النطاقات",
  workspaceSettings: "الإعدادات",
  workspaceStatusFilter: "حالة المشروع",
  workspaceAllStates: "كل الحالات",
  workspaceStates: {"none":"لم يُبنَ بعد","unknown":"الحالة غير متاحة","building":"قيد البناء","ready":"تم البناء","failed":"فشل","cancelled":"أُلغي"},
  selectProjects: 'تحديد', selectDone: 'إنهاء التحديد', selectAllShown: 'تحديد كل ما هو معروض', deleteSelected: 'حذف ({n} محددة)',
  deleteRow: 'حذف', deleteNamed: 'حذف المشروع "{t}"', confirmOne: 'حذف مشروع واحد؟', confirmMany: 'حذف {n} من المشاريع؟',
  confirmMore: 'و{n} أخرى', confirmHidden: '{n} من المحددة غير معروضة الآن بسبب البحث أو التصفية.', confirmGone: 'ما تحذفونه يختفي من القائمة.',
  confirmSite: 'إذا نشرتم موقعًا من مشروع كهذا فسيتوقف الموقع عن العمل. ويُغلق أيضًا رابط المعاينة الذي شاركتموه.', confirmUndo: 'بعد الحذف مباشرة يمكنكم الضغط على "تراجع".', keepProjects: 'لا، أبقوها',
  confirmDeleteYes: 'نعم، احذفوا', deletingProjects: 'جارٍ الحذف…', deletedOne: 'حُذف مشروع واحد.', deletedMany: 'حُذفت {n} من المشاريع.',
  notDeleted: 'لم تُحذف: {list}', deleteBusy: 'ما زال قيد البناء، يمكن حذفه عند انتهائه', undoDelete: 'تراجع', restoring: 'جارٍ الإرجاع…',
  restoredProjects: 'أُرجعت: {n}. يجب نشر الموقع المنشور من جديد.', notRestored: 'لم تُرجع: {list}',
  unconfirmed: 'تعذّر التأكد مما حدث لـ: {list}. أعيدوا تحميل الصفحة للتحقق.',
  workspaceDomainsNote: "يمكنكم فتح معاينة خاصة وتنزيل عملكم. سيظهر ربط اسم نطاق عام عندما يصبح هذا الخيار متاحًا.",
  workspaceTemplateList: [["موقع لنشاط تجاري","أريد موقعًا لنشاطي التجاري مع وصف للخدمات وطريقة مريحة للتواصل معي من الهاتف."],["صفحة هبوط","أريد صفحة هبوط تقدّم العرض وتتيح ترك البيانات."],["كتالوج","أريد كتالوجًا واضحًا مع فئات وصور وطريقة للسؤال عن منتج."]],
});

// For everyone (the owner, 2026-11-22: "מקטן שיודע לקרוא ועד למבוגר שלא מבין בכלל"; inbox 001 §6: the number of
// technical terms a person must know to start and finish is zero). These words replace the earlier ones on the entry,
// the first screen, the drawer, the preview and the history; tests/platform_for_everyone_browser.cjs counts the
// technical terms on those screens and fails when one comes back.
Object.assign(T.he, {
  hero: 'תארו במילים שלכם מה אתם צריכים.',
  workspaceLead: 'מספרים במילים פשוטות מה צריך. אנחנו מציעים, אתם מאשרים, ורואים את התוצאה.',
  how1: 'כותבים במילים פשוטות מה אתם צריכים.', how2: 'מקבלים הצעה עם מחיר, ומאשרים רק אם מתאים.',
  how3: 'רואים איך זה נראה, מבקשים שינויים במילים, ושומרים.',
  manage: 'אפשרויות', manageProject: 'אפשרויות הפרויקט', versions: 'היסטוריה', tab_versions: 'היסטוריה', noVersions: 'עוד אין שמירות קודמות.',
  download: 'הורדת הקבצים',
  publishNotConfigured: 'העלאה לאוויר עוד לא זמינה. בינתיים אפשר לראות איך זה נראה ולהוריד את הקבצים.',
  workspaceTemplates: 'רעיונות להתחלה', workspaceDomains: 'כתובת לאתר',
  workspaceDomainsNote: 'בינתיים אפשר לראות את האתר ולהוריד אותו. כתובת משלכם, כמו www.העסק-שלי.co.il, תופיע כאן כשהאפשרות תהיה זמינה.',
  welcomeHello: name => name ? `שלום ${name}! מה בונים היום?` : 'שלום! מה בונים היום?',
  welcomeCan: list => `רוצה לדעת מה אני יודע לבנות? אפשר לבנות ${list}.`, welcomeChipsLabel: 'הצעות להתחלה',
  welcomeChips: [
    { id: 'business', label: 'אתר לעסק', prompt: 'אני רוצה אתר לעסק שלי, עם מה שאני מציע, איפה אני נמצא ואיך יוצרים איתי קשר.' },
    { id: 'landing', label: 'דף נחיתה', prompt: 'אני רוצה דף נחיתה שמציג הצעה ומאפשר להשאיר פרטים.' },
    { id: 'game', label: 'משחק', prompt: 'אני רוצה משחק קטן שאפשר לשחק בו בטלפון ובמחשב.' },
    { id: 'app', label: 'אפליקציה', prompt: 'אני רוצה אפליקציה שנפתחת בטלפון ובמחשב, בלי להתקין כלום, שבה לקוחות קובעים תור.' },
  ],
  renameArchive: 'שינוי שם או ארכוב', renameNeedsProject: 'זמין כשפרויקט פתוח.', settingLanguage: 'שפה', settingTheme: 'מראה',
  themeOptions: { auto: 'לפי המכשיר', light: 'בהיר', dark: 'כהה' },
  welcomeBuildRunning: 'בנייה בתהליך',
  welcomeBuildOpen: title => `חזרה לבנייה של ״${title}״`,
  textSize: 'גודל טקסט', textSizes: { normal: 'רגיל', large: 'גדול', xlarge: 'גדול מאוד' },
  authLead: 'שום דבר לא נבנה ושום חיוב לא קורה בלי האישור שלכם.',
  specYours: 'הסיכום שלכם', specTitle: 'זה מה שנבנה', specFacts: 'פרטי העסק, כמו שכתבתם', specDefault: 'בחירה שלנו, אפשר לשנות',
  specPrice: 'מחיר', specNext: 'מה עכשיו',
  sketchTitle: 'סקיצת כיוון', sketchDraft: 'טיוטה', sketchFrameTitle: 'תצוגה מקדימה של הסקיצה: טיוטה, לא האתר הסופי',
  sketchColours: 'צבעים', sketchFonts: 'גופנים', sketchSections: 'חלקים בעמוד', sketchLoading: 'מציירים את הסקיצה…',
  sketchWordsPending: 'הכותרת והמילים הראשונות בדרך. אפשר להמשיך לענות בצ׳אט.',
  sketchWordsWritten: 'הכותרת והמילים הראשונות נכתבו על ידי מודל, והן עברו בדיקה. הניסוח הסופי נכתב בבנייה.',
  sketchWordsPlaceholders: 'הכותרת והמילים הראשונות הן מקום שמור. הניסוח הסופי נכתב בבנייה.',
  sketchWordsLate: 'הניסוח לא הגיע בזמן. הסקיצה נשארת עם מקום שמור למילים.',
  sketchError: 'הסקיצה לא נטענה. אפשר לנסות שוב.', sketchOld: 'סקיצה קודמת',
  sketchPay: n => `ניסוח חדש לסקיצה: ${n === 1 ? 'יחידה אחת' : n + ' יחידות'} מהיתרה שלכם`,
  sketchNoCredits: 'אין מספיק יתרה בחשבון, ולכן לא חויב כלום.', sketchPriceChanged: 'המחיר השתנה. לא חויב כלום; אפשר לבקש שוב.',
  sketchNote: 'זו סקיצה בלבד: שום דבר לא נבנה ושום חיוב לא קורה. עונים בצ׳אט, למשל "כן, זה הכיוון" או "בכחול כהה". שינוי צבע, גופן או סדר חינם; ניסוח חדש עולה יחידה אחת מהיתרה שלכם.',
  previewDevice: 'לראות כמו במחשב או כמו בטלפון', devDesktop: 'מחשב', devPhone: 'טלפון',
  // the build steps and the checks in the customer's words (the owner's example, screens 07 and 08; inbox 001 §6)
  stepPlanning: 'מתכננים מה לבנות', stepContract: 'מסכמים בדיוק מה ייבנה', stepInfra: 'מכינים את הבסיס',
  stepAssets: 'מכינים תמונות ואייקון', stepGenerate: 'בונים את האתר', stepGates: 'בודקים שהכול תקין ובטוח',
  stepPreview: 'מראים לכם איך זה נראה',
  noteGenerate: 'הבנייה, הבדיקות והתיקונים קורים ביחד. בסוף נדווח כמה תיקונים היו.',
  stepState: { done: 'הושלם', active: 'קורה עכשיו', pending: 'ממתין', failed: 'נכשל', skipped: 'לא בוצע' },
});
Object.assign(T.en, {
  hero: 'Describe what you need in your own words.',
  workspaceLead: 'Say in plain words what you need. We suggest, you approve, and you see the result.',
  how1: 'Write in plain words what you need.', how2: 'Get a proposal with a price, and approve it only if it suits you.',
  how3: 'See how it looks, ask for changes in words, and keep it.',
  manage: 'Options', manageProject: 'Project options', versions: 'History', tab_versions: 'History', noVersions: 'Nothing saved earlier yet.',
  download: 'Download the files',
  publishNotConfigured: 'Putting it online is not available yet. Meanwhile you can see how it looks and download the files.',
  workspaceTemplates: 'Ideas to start', workspaceDomains: 'Web address',
  workspaceDomainsNote: 'Meanwhile you can see your site and download it. An address of your own, like www.my-business.com, will appear here when it becomes available.',
  welcomeHello: name => name ? `Hi ${name}! What shall we build today?` : 'Hi! What shall we build today?',
  welcomeCan: list => `Want to know what I can build? I can build ${list}.`, welcomeChipsLabel: 'Ways to start',
  welcomeChips: [
    { id: 'business', label: 'A business site', prompt: 'I want a website for my business with what I offer, where I am and how to reach me.' },
    { id: 'landing', label: 'A landing page', prompt: 'I want a landing page that shows an offer and lets people leave their details.' },
    { id: 'game', label: 'A game', prompt: 'I want a small game I can play on my phone and computer.' },
    { id: 'app', label: 'An app', prompt: 'I want an app that opens on the phone and the computer, nothing to install, where customers book appointments.' },
  ],
  renameArchive: 'Rename or archive', renameNeedsProject: 'Available when a project is open.', settingLanguage: 'Language', settingTheme: 'Appearance',
  themeOptions: { auto: 'Match my device', light: 'Light', dark: 'Dark' },
  welcomeBuildRunning: 'A build in progress',
  welcomeBuildOpen: title => `Back to the build of "${title}"`,
  textSize: 'Text size', textSizes: { normal: 'Normal', large: 'Large', xlarge: 'Extra large' },
  authLead: 'Nothing is built and nothing is charged without your approval.',
  specYours: 'Your summary', specTitle: 'This is what we will build', specFacts: 'Your business details, as you wrote them',
  specDefault: 'our choice, you can change it', specPrice: 'Price', specNext: 'What now',
  sketchTitle: 'Direction sketch', sketchDraft: 'Draft', sketchFrameTitle: 'Preview of the sketch: a draft, not the final site',
  sketchColours: 'Colours', sketchFonts: 'Fonts', sketchSections: 'Sections', sketchLoading: 'Drawing the sketch…',
  sketchWordsPending: 'The headline and first words are on their way. You can keep answering in the chat.',
  sketchWordsWritten: 'The headline and first words were written by a model and passed a check. The final wording is written at build.',
  sketchWordsPlaceholders: 'The headline and first words are placeholders. The final wording is written at build.',
  sketchWordsLate: 'The wording did not arrive in time. The sketch keeps placeholders for the words.',
  sketchError: 'The sketch did not load. You can try again.', sketchOld: 'Earlier sketch',
  sketchPay: n => `New wording for the sketch: ${n === 1 ? 'one credit' : n + ' credits'}`,
  sketchNoCredits: 'Not enough credits in the account, so nothing was charged.', sketchPriceChanged: 'The price changed. Nothing was charged; you can ask again.',
  sketchNote: 'This is a sketch only: nothing is built and nothing is charged. Answer in the chat, for example "yes, that direction" or "in dark blue". A change of colour, font or order is free; new wording costs one credit.',
  previewDevice: 'See it as on a computer or on a phone', devDesktop: 'Computer', devPhone: 'Phone',
  stepPlanning: 'Planning what to build', stepContract: 'Agreeing exactly what gets built', stepInfra: 'Preparing the basics',
  stepAssets: 'Preparing images and an icon', stepGenerate: 'Building your site', stepGates: 'Checking it works and is safe',
  stepPreview: 'Showing you how it looks',
  noteGenerate: 'Building, testing and repairs happen together. At the end we report how many repairs there were.',
  stepState: { done: 'Done', active: 'Happening now', pending: 'Waiting', failed: 'Failed', skipped: 'Not done' },
});

// Arabic, the same plain words (2026-11-23). Written by Claude, not yet independently reviewed like the 2026-11-22 block.
Object.assign(T.ar, {
  hero: 'صِفوا بكلماتكم ما تحتاجونه.',
  workspaceLead: 'قولوا بكلمات بسيطة ما تحتاجونه. نحن نقترح، وأنتم توافقون، وترون النتيجة.',
  how1: 'تكتبون بكلمات بسيطة ما تحتاجونه.', how2: 'تحصلون على اقتراح مع السعر، وتوافقون فقط إذا ناسبكم.',
  how3: 'ترون كيف يبدو، وتطلبون التغييرات بالكلمات، وتحفظون.',
  manage: 'خيارات', manageProject: 'خيارات المشروع', versions: 'السجلّ', tab_versions: 'السجلّ', noVersions: 'لا توجد حفظات سابقة بعد.',
  download: 'تنزيل الملفات',
  publishNotConfigured: 'النشر على الإنترنت غير متاح بعد. في هذه الأثناء يمكنكم رؤية كيف يبدو وتنزيل الملفات.',
  workspaceTemplates: 'أفكار للبدء', workspaceDomains: 'عنوان للموقع',
  workspaceDomainsNote: 'في هذه الأثناء يمكنكم رؤية موقعكم وتنزيله. عنوان خاص بكم، مثل www.my-business.com، سيظهر هنا عندما يصبح متاحًا.',
  welcomeHello: name => name ? `أهلًا ${name}! ماذا نبني اليوم؟` : 'أهلًا! ماذا نبني اليوم؟',
  welcomeCan: list => `هل تريد أن تعرف ماذا أستطيع أن أبني؟ يمكنني أن أبني ${list}.`, welcomeChipsLabel: 'اقتراحات للبداية',
  welcomeChips: [
    { id: 'business', label: 'موقع لنشاط تجاري', prompt: 'أريد موقعًا لنشاط تجاري مع تفصيل للخدمات وطريقة سهلة للتواصل.' },
    { id: 'landing', label: 'صفحة هبوط', prompt: 'أريد صفحة هبوط تقدّم عرضًا وتتيح ترك البيانات.' },
    { id: 'app', label: 'تطبيق', prompt: 'أريد تطبيقًا يُفتح على الهاتف والحاسوب دون تثبيت أي شيء، يحجز فيه العملاء مواعيد.' },
  ],
  renameArchive: 'تغيير الاسم أو الأرشفة', renameNeedsProject: 'متاح عند فتح مشروع.', settingLanguage: 'اللغة', settingTheme: 'المظهر',
  themeOptions: { auto: 'حسب جهازي', light: 'فاتح', dark: 'داكن' },
  welcomeBuildRunning: 'عملية بناء جارية',
  welcomeBuildOpen: title => `العودة إلى بناء «${title}»`,
  textSize: 'حجم النص', textSizes: { normal: 'عادي', large: 'كبير', xlarge: 'كبير جدًا' },
  authLead: 'لا يُبنى شيء ولا يُخصم شيء من دون موافقتكم.',
  specYours: 'ملخّصكم', specTitle: 'هذا ما سنبنيه', specFacts: 'تفاصيل عملكم، كما كتبتموها', specDefault: 'اختيارنا، يمكن تغييره',
  specPrice: 'السعر', specNext: 'ماذا الآن',
  sketchTitle: 'رسم الاتجاه', sketchDraft: 'مسودة', sketchFrameTitle: 'معاينة الرسم: مسودة وليس الموقع النهائي',
  sketchColours: 'الألوان', sketchFonts: 'الخطوط', sketchSections: 'أقسام الصفحة', sketchLoading: 'نرسم الرسم الأولي…',
  sketchWordsPending: 'العنوان والكلمات الأولى في الطريق. يمكنكم متابعة الإجابة في المحادثة.',
  sketchWordsWritten: 'كتب نموذج العنوان والكلمات الأولى وتم فحصها. تُكتب الصياغة النهائية عند البناء.',
  sketchWordsPlaceholders: 'العنوان والكلمات الأولى أماكن محجوزة. تُكتب الصياغة النهائية عند البناء.',
  sketchWordsLate: 'لم تصل الصياغة في الوقت المناسب. يبقى الرسم بأماكن محجوزة للكلمات.',
  sketchError: 'لم يُحمَّل الرسم. يمكنكم المحاولة مرة أخرى.', sketchOld: 'رسم سابق',
  sketchPay: n => `صياغة جديدة للرسم: ${n === 1 ? 'رصيد واحد' : n + ' أرصدة'}`,
  sketchNoCredits: 'لا يوجد رصيد كافٍ في الحساب، لذلك لم يُحتسب أي رسم.', sketchPriceChanged: 'تغيّر السعر. لم يُحتسب أي رسم؛ يمكنكم الطلب مرة أخرى.',
  sketchNote: 'هذا رسم أولي فقط: لا يُبنى شيء ولا يُحتسب أي رسم. أجيبوا في المحادثة، مثلاً "نعم، هذا الاتجاه" أو "بالأزرق الداكن". تغيير اللون أو الخط أو الترتيب مجاني؛ الصياغة الجديدة تكلّف رصيدًا واحدًا.',
  previewDevice: 'المشاهدة كما على الحاسوب أو كما على الهاتف', devDesktop: 'حاسوب', devPhone: 'هاتف',
  stepPlanning: 'نخطّط لما سنبنيه', stepContract: 'نتّفق بالضبط على ما سيُبنى', stepInfra: 'نجهّز الأساس',
  stepAssets: 'نجهّز الصور والأيقونة', stepGenerate: 'نبني موقعكم', stepGates: 'نتحقق من أن كل شيء يعمل وآمن',
  stepPreview: 'نريكم كيف يبدو',
  noteGenerate: 'البناء والفحص والإصلاحات تحدث معًا. في النهاية نخبركم كم إصلاحًا كان.',
  stepState: { done: 'اكتمل', active: 'يحدث الآن', pending: 'في الانتظار', failed: 'فشل', skipped: 'لم يُنفَّذ' },
});

const $ = id => document.getElementById(id);
const t = key => (T[S.lang] && T[S.lang][key]) ?? T.en[key] ?? key;

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat()) if (kid !== null && kid !== undefined && kid !== false) el.append(kid.nodeType ? kid : String(kid));
  return el;
}

/* ---------- API ---------- */
class ApiError extends Error {
  constructor(status, detail) { super(typeof detail === 'string' ? detail : (detail && (detail.error || detail.reason)) || `HTTP ${status}`); this.status = status; this.detail = detail; }
}
async function api(path, { method = 'GET', body, raw = false } = {}) {
  // The session travels in the HttpOnly cookie set by the server; the token is
  // never readable by or stored in this page.
  const headers = {};
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  let res;
  // A request that never answers must not freeze the page (2026-10-08: the
  // change panel kept saying "sent" after the candidate was ready).
  const ctl = typeof AbortController === 'function' ? new AbortController() : null;
  const timer = ctl ? setTimeout(() => ctl.abort(), 125000) : null;
  try { res = await fetch(path, { method, headers, credentials: 'same-origin', signal: ctl ? ctl.signal : undefined, body: body === undefined ? undefined : JSON.stringify(body) }); }
  catch (e) { throw new ApiError(0, e && e.name === 'AbortError' ? 'timeout' : t('errNet')); }
  finally { if (timer) clearTimeout(timer); }
  if (raw && res.ok) return res;
  let data = null;
  const text = await res.text();
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!res.ok) {
    const detail = data && typeof data === 'object' && 'detail' in data ? data.detail : data;
    if (res.status === 401 && S.signedIn) signOutLocal();
    throw new ApiError(res.status, detail);
  }
  return data;
}
// A second tab on a deleted project (2026-12-26): the server's 410, said in the screen's language.
T.he.serverSaid.project_gone = 'הפרויקט הזה נמחק.';
T.en.serverSaid.project_gone = 'This project was deleted.';
T.ar.serverSaid.project_gone = 'تم حذف هذا المشروع.';
T.he.serverSaid.rights_answer_refused = 'התשובה לא נשמרה כי הבקשה השתנתה. אפשר לנסות שוב.';
T.en.serverSaid.rights_answer_refused = 'The answer was not kept because the request changed. You can try again.';
T.ar.serverSaid.rights_answer_refused = 'لم تُحفظ الإجابة لأن الطلب تغيّر. يمكنك المحاولة مرة أخرى.';
function explain(err) {
  if (!(err instanceof ApiError)) return String(err && err.message || err);
  const msg = err.message || '';
  // Rate limits (2026-11-26, omni_prod/rate_limits.py): the server says it in Hebrew, Arabic and English, with the wait in
  // minutes; this screen shows its sentence in the screen's language. A 429 without those sentences gets err429.
  const limited = err.detail && ['rate_limited', 'rate_limit_unavailable'].includes(err.detail.error) && err.detail.messages;
  if (limited && typeof limited[S.lang] === 'string') return limited[S.lang];
  if (err.status === 429) return t('err429');
  // The hero card's translation step failed (2026-12-21): the server says it in the three languages, never the class name.
  const heroSaid = err.status === 422 && err.detail && err.detail.error === 'hero_preview_failed' && err.detail.messages;
  if (heroSaid && typeof heroSaid[S.lang] === 'string') return heroSaid[S.lang];
  // A named 503 of the logo and photo cards (2026-12-20): the server says what is missing in Hebrew, Arabic and English;
  // the screen shows its sentence in the screen's language, never the English one.
  const unanswered = err.status === 409 && err.detail && ['photo_consent_needed', 'photo_consent_refused'].includes(err.detail.error) && err.detail.messages;
  if (unanswered && typeof unanswered[S.lang] === 'string') return unanswered[S.lang];
  const rightsAsked = err.status === 409 && err.detail && err.detail.error === 'rights_question' && err.detail.messages;
  if (rightsAsked && typeof rightsAsked[S.lang] === 'string') return rightsAsked[S.lang];
  const unavailable = err.status === 503 && err.detail && err.detail.messages;
  if (unavailable && typeof unavailable[S.lang] === 'string') return unavailable[S.lang];
  if (err.status === 402 && err.detail && err.detail.error === 'plan_cannot_authorize_cost') return t('errPlanNotIncluded');
  if (err.status === 402 && err.detail && err.detail.error === 'build_allowance_exhausted') return t('errAllowanceExhausted');
  // A 401 on the sign-in screen means wrong credentials, not an expired session.
  if (err.status === 401 && !S.signedIn) return t('errBadCreds');
  if ((err.status === 400 || err.status === 409) && /already exists/i.test(msg)) return t('errAccountExists');
  if (err.detail && err.detail.code === 'project_limit_reached') {
    const used = Number(err.detail.active_projects);
    const max = Number(err.detail.max_projects);
    const count = Number.isFinite(used) && Number.isFinite(max) ? ` (${used}/${max})` : '';
    return S.lang === 'he'
      ? 'הגעתם למכסת הפרויקטים הפעילים' + count + '. ניתן לארכב פרויקט קיים או לשנות תוכנית. זו לא בעיה של יתרה.'
      : S.lang === 'ar'
        ? 'وصلتم إلى الحد الأقصى للمشاريع النشطة' + count + '. يمكنكم أرشفة مشروع قائم أو تغيير الخطة. هذه ليست مشكلة في الرصيد.'
        : 'Active project limit reached' + count + '. Archive an existing project or change plan. This is not a balance issue.';
  }
  if (err.detail && err.detail.error === 'attachments_not_ready') return t('attachmentSchema');
  if (err.detail && err.detail.error === 'capability_not_feasible') return capabilityBlockMessage(err.detail);
  if (err.detail && ['spec_not_approved', 'plan_not_verified', 'approval_state_unavailable', 'brief_stale'].includes(err.detail.error))
    return t(`b_${err.detail.error}`);     // a human sentence, never the server's English (the status stays 409)
  const said = err.detail && typeof err.detail.error === 'string' ? (t('serverSaid') || {})[err.detail.error] : null;
  const conflict = err.detail && typeof err.detail.error === 'string' ? (t('conflictSaid') || {})[err.detail.error] : null;
  if (conflict) return conflict;                // warehouse 142: the approval's and the plan's 409 codes, in words
  if (said) return said;                    // plain words in the customer's language, never the server's English sentence
  switch (err.status) {
    case 0: return err.detail === 'timeout' ? t('errTimeout') : t('errNet');
    case 401: return t('err401');
    case 402: return t('err402') + msg;
    case 403: return t('err403');
    case 404: return t('err404');
    case 409: return (err.detail && err.detail.message) || t('err409');
    case 422: return (err.detail && err.detail.message) || msg;
    case 503: return (err.detail && err.detail.error === 'conversation_not_ready') ? t('convNotReady')
      : (err.detail && err.detail.message) || (t('err503') + msg);
    default: return err.status >= 500 ? t('err5xx') : msg;
  }
}
const pid = () => encodeURIComponent(S.projectId);

/* ---------- text size (the owner, 2026-11-22: readable for an older person too) ---------- */
// Three sizes, kept on this device. The whole page is sized in rem, so the root size scales every text.
const TEXT_SIZES = ['normal', 'large', 'xlarge'];
let currentTextSize = (() => {
  try { const s = localStorage.getItem('148ai_text'); return TEXT_SIZES.includes(s) ? s : 'normal'; }
  catch { return 'normal'; }          // private mode: the size still changes, it is just not kept after a reload
})();
function applyTextSize() {
  document.documentElement.dataset.text = currentTextSize;
  if ($('textSizeBtn')) $('textSizeBtn').textContent = `${t('textSize')}: ${t('textSizes')[currentTextSize]}`;
  if ($('textSizeBtn2')) $('textSizeBtn2').textContent = t('textSizes')[currentTextSize];   // in the settings the row's own label says "text size"
  const tsLabel = `${t('textSize')}: ${t('textSizes')[currentTextSize]}`;
  if ($('textSizeBtn2')) { $('textSizeBtn2').setAttribute('aria-label', tsLabel); }
}
function nextTextSize() {
  currentTextSize = TEXT_SIZES[(TEXT_SIZES.indexOf(currentTextSize) + 1) % TEXT_SIZES.length];
  try { localStorage.setItem('148ai_text', currentTextSize); } catch { /* see above */ }
  applyTextSize();
}

/* ---------- theme (the owner, 2026-11-30: light or dark, kept on this device) ---------- */
// auto = follow the device (the CSS media query); light and dark set data-theme on the root, which the CSS reads.
const THEMES = ['auto', 'light', 'dark'];
let currentTheme = (() => {
  try { const s = localStorage.getItem('148ai_theme'); return THEMES.includes(s) ? s : 'auto'; }
  catch { return 'auto'; }            // private mode: the choice still applies, it is just not kept after a reload
})();
function applyTheme() {
  if (currentTheme === 'auto') delete document.documentElement.dataset.theme; else document.documentElement.dataset.theme = currentTheme;
  const pick = $('themePick'); if (!pick) return;
  pick.replaceChildren(...THEMES.map(k => h('option', { value: k, selected: k === currentTheme }, t('themeOptions')[k])));
  pick.value = currentTheme;
}
function chooseTheme(value) {
  if (!THEMES.includes(value)) throw new Error(`unknown theme: ${value}`);
  currentTheme = value;
  try { localStorage.setItem('148ai_theme', currentTheme); } catch { /* see above */ }
  applyTheme();
}

/* ---------- language ---------- */
function applyLang() {
  document.documentElement.lang = S.lang;
  document.documentElement.dir = (LANGS[S.lang] || LANGS.he).dir;
  document.querySelectorAll('[data-i18n]').forEach(el => { el.textContent = t(el.dataset.i18n); });
  document.querySelectorAll('[data-i18n-label]').forEach(el => { el.setAttribute('aria-label', t(el.dataset.i18nLabel)); el.title = t(el.dataset.i18nLabel); });
  if ($('chatForm') && $('chatExpand')) updateComposerExpandButton($('chatForm').classList.contains('composerExpanded'));
  showAnswering();                    // another project or another language
  if ($('passwordToggle')) { const label = t($('password').type === 'password' ? 'showPassword' : 'hidePassword'); $('passwordToggle').setAttribute('aria-label', label); $('passwordToggle').title = label; }
  document.querySelectorAll('[data-i18n-placeholder]').forEach(el => { el.placeholder = t(el.dataset.i18nPlaceholder); });
  for (const pick of [$('langBtn'), $('langBtn2')]) {
    if (!pick.options.length) pick.append(...Object.entries(LANGS).map(([code, l]) => h('option', { value: code, lang: code, dir: l.dir }, l.name)));
    pick.value = S.lang;
  }
  $('chatInput').placeholder = t('chatPlaceholder'); updateChatCount();
  applyTextSize(); applyTheme();
  $('publishNote').textContent = t('publishNotConfigured');
  document.title = t('docTitle');
  renderBanner(); renderDiscovery(); renderPlan(); renderTrack(); renderVersions(); renderEvidence(); renderPreview(); renderMod();
  renderProjects(); renderWorkspaceBalance(); renderChat(); renderArch(); renderTabs(); syncStageButtons();
  if (window.VE) VE.render();
}

/* ---------- profile (the owner 2026-11-29: every user has a name, language and business) ----------
   S.me.display_name / preferred_lang / business_name come from GET /api/v28/me, null until the customer gives them. The
   name is asked at sign-up and, for an account that has none, once in a small prompt; it is never invented, and it is
   always put on the page as text (textContent), never as HTML. */
const PROFILE_WORDS = {
  he: { firstName: 'שם פרטי', signupTitle: 'יצירת חשבון חדש', needName: 'כתבו שם פרטי (עד 80 תווים).', profileTitle: 'הפרופיל שלי', profileName: 'שם',
    profileLang: 'שפה מועדפת', profileLangNone: 'לא נבחרה', profileBusiness: 'שם העסק (לא חובה)', profileSave: 'שמירה', profileSaved: 'נשמר.',
    profilePromptTitle: 'איך לקרוא לך?', profilePromptLater: 'אחר כך', profileBusinessLong: 'שם העסק ארוך מדי (עד 120 תווים).' },
  en: { firstName: 'First name', signupTitle: 'Create a new account', needName: 'Enter a first name (up to 80 characters).', profileTitle: 'My profile', profileName: 'Name',
    profileLang: 'Preferred language', profileLangNone: 'Not chosen', profileBusiness: 'Business name (optional)', profileSave: 'Save', profileSaved: 'Saved.',
    profilePromptTitle: 'What should we call you?', profilePromptLater: 'Later', profileBusinessLong: 'The business name is too long (up to 120 characters).' },
  ar: { firstName: 'الاسم الأول', signupTitle: 'إنشاء حساب جديد', needName: 'أدخلوا الاسم الأول (حتى 80 حرفًا).', profileTitle: 'ملفي', profileName: 'الاسم',
    profileLang: 'اللغة المفضلة', profileLangNone: 'غير محددة', profileBusiness: 'اسم العمل (اختياري)', profileSave: 'حفظ', profileSaved: 'تم الحفظ.',
    profilePromptTitle: 'كيف نناديك؟', profilePromptLater: 'لاحقًا', profileBusinessLong: 'اسم العمل طويل جدًا (حتى 120 حرفًا).' },
};
// merged into the word tables without an `Object.assign(T.<lang>, {` of its own: tests read the last such table as the one that wins
for (const [lang, words] of Object.entries(PROFILE_WORDS)) Object.assign(T[lang], words);
const normName = v => String(v || '').normalize('NFC').split(/\s+/).filter(Boolean).join(' ');
// every word of a name draws something (the greeting shows the first word alone): the server's rule (creator_profiles._draws)
const BLANK_LOOKING = /^[\u2800\u{1D159}\u{13441}\u{13442}\u303F\u3164\u115F\u1160\uFFA0]$/u;
const drawsSomething = c => /[\p{L}\p{N}\p{S}\p{P}]/u.test(c) && !BLANK_LOOKING.test(c) && !/\p{Default_Ignorable_Code_Point}/u.test(c);
const everyWordDraws = name => name.split(' ').every(word => [...word].some(drawsSomething));
const PROFILE_ASKED = id => `148ai_profile_asked_${id}`;
function profileAsked() {
  try { return Boolean(S.me && localStorage.getItem(PROFILE_ASKED(S.me.id))); } catch { return false; }
}
function registerName() {
  // the sign-up asks for the first name: without it the field is focused, the reason is said and no account is created
  const name = normName($('firstName').value);
  if (name && [...name].length <= 80 && everyWordDraws(name)) return name;       // code points, as the server counts them (not UTF-16 units)
  $('firstName').focus();
  $('authMsg').className = 'msg'; $('authMsg').textContent = t('needName');
  return '';
}
function renderProfile() {
  if (!S.me) { $('profilePrompt').hidden = true; return; }
  const sel = $('profileLang');
  if (!sel.options.length) sel.append(h('option', { value: '' }, t('profileLangNone')), ...Object.entries(LANGS).map(([code, l]) => h('option', { value: code, lang: code, dir: l.dir }, l.name)));
  sel.options[0].textContent = t('profileLangNone');
  $('profileName').value = S.me.display_name || '';
  sel.value = S.me.preferred_lang || '';
  $('profileBusiness').value = S.me.business_name || '';
  syncProfilePrompt();
}
/* The prompt shows where the customer is not inside a project (the welcome, an empty workspace): it takes room from the chat
   column, and an open conversation (a build card, its buttons) must keep all of it. Called from renderProfile and selectProject (every change of S.projectId passes there). */
function syncProfilePrompt() {
  // profile_ready false (the server is ahead of migration 054): the name is unknown, not missing, so nothing is asked
  $('profilePrompt').hidden = !S.me || S.me.profile_ready !== true || Boolean(S.me.display_name) || Boolean(S.projectId) || profileAsked();
}
async function saveProfile(fields, msg) {
  msg.className = 'msg'; msg.textContent = '';
  const name = normName(fields.display_name), business = fields.business_name === null ? null : normName(fields.business_name);
  if (!name || [...name].length > 80 || !everyWordDraws(name)) { msg.textContent = t('needName'); return false; }
  if (business !== null && [...business].length > 120) { msg.textContent = t('profileBusinessLong'); return false; }
  try {
    const d = await api('/api/v28/me/profile', { method: 'PUT', body: { display_name: name, preferred_lang: fields.preferred_lang, business_name: business || null } });
    Object.assign(S.me, { display_name: d.profile.display_name, preferred_lang: d.profile.preferred_lang, business_name: d.profile.business_name });
    renderProfile();
    if (!S.projectId) renderChat();                          // the welcome says the new name at once
    msg.className = 'msg ok'; msg.textContent = t('profileSaved');
    return true;
  } catch (e) { msg.textContent = explain(e); return false; }
}
function wireProfile() {
  $('profileForm').addEventListener('submit', e => {
    e.preventDefault();
    saveProfile({ display_name: $('profileName').value, preferred_lang: $('profileLang').value || null, business_name: $('profileBusiness').value }, $('profileMsg'));
  });
  $('profilePrompt').addEventListener('submit', async e => {
    e.preventDefault();
    // the prompt only gives the name: language and business stay as they are (null when never given)
    await saveProfile({ display_name: $('profilePromptName').value, preferred_lang: S.me.preferred_lang || null, business_name: S.me.business_name || null }, $('profilePromptMsg'));
  });
  $('profilePromptLater').addEventListener('click', () => {
    try { localStorage.setItem(PROFILE_ASKED(S.me.id), '1'); } catch { /* asked again next time: harmless */ }
    $('profilePrompt').hidden = true;
  });
}

/* ---------- auth ---------- */
function signOutLocal() {
  S.signedIn = false; S.me = null; S.projectId = ''; writeProjectLink('');
  $('profilePrompt').hidden = true;
  $('nameRow').hidden = true; $('authTitle').dataset.i18n = 'signinTitle'; $('authTitle').textContent = t('signinTitle');   // back to sign-in
  S.projects = []; projectBuildStates.clear(); projectDrafts.clear(); projectStateRequests.clear();
  S.lastShownProject = null;
  voiceDrop(); $('voiceNote').hidden = true;
  $('chatInput').value = ''; updateChatCount(); $('followup').value = ''; $('sbSearch').value = '';
  if ($('workspaceDialog').open) $('workspaceDialog').close();
  if ($('deleteDialog').open) $('deleteDialog').close();
  if ($('characterDialog').open) $('characterDialog').close();
  characterFailure = null;                                 // nor what was said about them
  $('workspaceDialogBody').replaceChildren();             // nor its character pictures
  hideDeleteNotice();                                     // another account must not see this one's names or undo
  $('sbSettings').open = false;
  closeSidebarMobile();
  renderProjects();
  Object.values(S.timers).forEach(clearTimeout); S.timers = {};
  showView();
}
async function authSubmit(kind) {
  const email = $('email').value.trim(), password = $('password').value;
  const msg = $('authMsg'); msg.className = 'msg'; msg.textContent = '';
  if (!email.includes('@') || password.length < 10) { msg.textContent = t('needEmail'); return; }
  const displayName = kind === 'register' ? registerName() : null;
  if (kind === 'register' && !displayName) return;
  try {
    const path = kind === 'register' ? '/api/v28/auth/register' : '/api/v28/auth/login';
    if (kind === 'register') await api(path, { method: 'POST', body: { email, password, display_name: displayName } });
    else
    await api(path, { method: 'POST', body: { email, password } });
    $('password').value = '';
    $('password').type = 'password';
    $('passwordToggle').setAttribute('aria-pressed', 'false');
    $('passwordToggle').setAttribute('aria-label', t('showPassword'));
    await enterWorkspace();
  } catch (e) {
    msg.textContent = explain(e);
    const exists = e instanceof ApiError && [400, 409].includes(e.status)
      && /already exists/i.test(String(e.message || ''));
    if (kind === 'register' && exists) {
      $('authTitle').dataset.i18n = 'signinTitle'; $('authTitle').textContent = t('signinTitle');
      $('nameRow').hidden = true;
      $('email').focus();
    }
  }
}
async function logout() {
  try { await api('/api/v28/auth/logout', { method: 'POST' }); } catch { /* local sign-out still happens */ }
  voiceForget();                   // signing out by choice leaves nothing here
  signOutLocal();
}

/* ---------- views ---------- */
function showView() {
  const signedIn = Boolean(S.signedIn && S.me);
  $('welcomeView').hidden = signedIn;
  $('workspaceView').hidden = !signedIn;
  $('accountBox').hidden = !signedIn;
  $('sbCharacters').hidden = !(signedIn && S.me.saved_characters === true);
  document.body.classList.toggle('signed-in', signedIn);
  document.body.classList.toggle('signed-out', !signedIn);
  if (signedIn) {
    const unverified = S.me.email_verified === false ? ` (${t('emailUnverified')})` : '';
    $('accountEmail').textContent = S.me.email + unverified;
    $('sbEmail').textContent = S.me.email + unverified;
    renderWorkspaceBalance();
  }
  renderBanner();
}
function renderBanner() {
  const b = $('backendBanner');
  const show = Boolean(S.me) && !S.durable;
  b.hidden = !show;
  if (show) b.innerHTML = t('backendMissing'); // static copy from T, no user data
}
/* The owner's alert (omni_prod/credit_alert.py, 2026-12-01): a provider that is out of credit, or about to be. The server answers
   a 403 to every other account, so only the owner's account asks (is_founder, as for the technical blocks). The text is the
   server's, set as text. */
async function loadOwnerAlerts() {
  const box = $('ownerAlertBanner');
  if (!ownerView()) { box.hidden = true; return; }
  try {
    const d = await api('/api/v28/owner/alerts');
    const lines = (d.alerts || []).map(a => (a.message && (a.message[S.lang] || a.message.en)) || '').filter(Boolean);
    box.replaceChildren(...lines.map(line => h('div', {}, line)));
    box.hidden = lines.length === 0;
  } catch { box.hidden = true; }      // an alert that cannot be read is not a page that cannot be used
}
async function loadStatus() {
  try { const s = await api('/api/v28/m5/status'); S.durable = !(s.blockers || []).includes('durable_postgres_s3_backend_required'); }
  catch { S.durable = false; }
}
async function enterWorkspace() {
  S.me = await api('/api/v28/me');
  voiceButton();
  S.signedIn = true;
  await loadStatus();
  loadOwnerAlerts();
  showView();
  renderProfile();
  await loadProjects({ entering: true });
}

/* ---------- projects ---------- */
/* The owner, 2026-11-29: signing in lands on the welcome ("ברוך הבא, <name>", "מה תרצה לבנות היום?"), not on the last
   project's chat. Only an explicit link opens a project on entry: the address `#project=<id>` that selectProject writes
   while a project is open, so a reload (a build running, directive 2026-10-09 section 12) returns to it, and a link
   the customer keeps. A new tab, a new sign-in or a sign-out starts without it. The "last project" is no longer
   remembered anywhere: the projects stay in the sidebar, and a build still running is offered on the welcome. */
function linkedProject() {
  const m = /^#project=([\w.-]{1,128})$/.exec(location.hash || '');
  return m ? m[1] : '';
}
function writeProjectLink(id) {
  try { history.replaceState(null, '', id ? `#project=${encodeURIComponent(id)}` : location.pathname + location.search); } catch { /* no history API: no deep link */ }
}
async function loadProjects({ entering = false } = {}) {
  const d = await api('/api/v28/projects');
  S.projects = (d.projects || []).filter(p => !p.archived_at && p.status !== 'ARCHIVED');
  if (entering) S.projectId = linkedProject();
  if (!S.projects.find(p => p.id === S.projectId)) S.projectId = entering ? '' : (S.projects[0] ? S.projects[0].id : '');
  renderProjects();
  await selectProject(S.projectId);
}
function renderProjects() {
  const sel = $('projectSelect');
  sel.replaceChildren(...S.projects.map(p => h('option', { value: p.id, selected: p.id === S.projectId }, p.title || t('untitled'))));
  // the owner, 2026-11-22: nobody is asked to name a project before saying what they want. The conversation box is
  // always there; the first message creates the project and names it (submitChat, titleFrom).
  $('projectMenuBtn').disabled = !S.projectId;
  $('renameHint').hidden = Boolean(S.projectId);                // said, not just greyed out
  renderSidebarProjects();
  const cur = S.projects.find(p => p.id === S.projectId);
  const title = cur ? (cur.title || t('untitled')) : S.projects.length ? t('newProject') : '148AI';
  $('chatTitle').textContent = title;
  renderWorkspaceHeader();
}
const projectBuildStates = new Map();
const projectDrafts = new Map();
function renderWorkspaceBalance() {
  const credits = S.me?.subscription?.credits_remaining;
  const balance = $('sbBalance');
  balance.hidden = !Number.isFinite(credits);
  balance.textContent = balance.hidden ? '' : `${t('creditsRemaining')} · ${new Intl.NumberFormat(locale()).format(credits)}`;
}
async function refreshWorkspaceBalance() {
  const account = S.me;
  if (!account) return;
  try {
    const subscription = await api('/api/v28/me/subscription');
    if (S.me !== account) return;
    account.subscription = subscription;
    renderWorkspaceBalance();
  } catch { /* Keep the last balance returned for this account. */ }
}
function projectStatus(p) {
  const status = String(projectBuildStates.get(p.id) ?? p.last_build_status ?? '').toLowerCase();
  if (['queued', 'running', 'building'].includes(status)) return 'building';
  return ['none', 'ready', 'failed', 'cancelled'].includes(status) ? status : 'unknown';
}
// review F2 (2026-11-22): GET /api/v28/projects carries no build status, so every project not opened in this session read
// "status unavailable" and the status filter missed it. The latest build of each listed project is read once per
// session -- at most 30 projects, 3 requests at a time; a project whose status cannot be read stays "unavailable".
const projectStateRequests = new Set();
async function loadProjectStates(projects) {
  const queue = projects.filter(p => !projectBuildStates.has(p.id) && !p.last_build_status && !projectStateRequests.has(p.id)).slice(0, 30);
  if (!queue.length || !S.signedIn) return;
  queue.forEach(p => projectStateRequests.add(p.id));
  let changed = false;
  const worker = async () => {
    for (let p = queue.shift(); p; p = queue.shift()) {
      if (!S.projects.some(x => x.id === p.id)) continue;       // deleted while it waited in the queue: nothing is asked
      try {
        const d = await api(`/api/v28/projects/${encodeURIComponent(p.id)}/builds/latest`);
        if (d && 'build' in d) { projectBuildStates.set(p.id, d.build ? String(d.build.status || '').toLowerCase() : 'none'); changed = true; }
      } catch { /* stays "status unavailable": said, not guessed */ }
    }
  };
  await Promise.all([worker(), worker(), worker()]);
  if (!changed) return;
  renderSidebarProjects();
  if (!S.projectId) renderChat();                           // the welcome offers a build that is still running
  if ($('workspaceDialog').open && $('workspaceProjectList')) renderProjectCatalogue();
}
function rememberBuildState(status) {
  if (!S.projectId || projectBuildStates.get(S.projectId) === status) return;
  projectBuildStates.set(S.projectId, status);
  renderSidebarProjects();
  if ($('workspaceDialog').open && $('workspaceProjectList')) renderProjectCatalogue();
}
function orderedProjects(query) {
  const q = query.trim().toLocaleLowerCase();
  return S.projects.filter(p => (p.title || t('untitled')).toLocaleLowerCase().includes(q))
    .sort((a, b) => String(b.updated_at || b.created_at || '').localeCompare(String(a.updated_at || a.created_at || '')));
}
function showProjectRows(list, projects, rowExtra = null) {
  const focusedId = list.contains(document.activeElement) ? document.activeElement.dataset.project : null;
  const focusedDelete = list.contains(document.activeElement) ? document.activeElement.dataset.delete : null;
  list.replaceChildren(...projects.map(p => {
    const status = projectStatus(p);
    const title = p.title || t('untitled');
    return h('li', {}, h('button', { type: 'button', 'data-project': p.id, title,
      'aria-current': p.id === S.projectId ? 'true' : 'false', onclick: () => {
        if ($('workspaceDialog').open) $('workspaceDialog').close();
        closeSidebarMobile();
        if (p.id !== S.projectId) selectProject(p.id);
      } },
      h('span', { class: 'ttl', dir: 'auto' }, title),
      h('span', { class: `sbStatus is-${status}` }, t('workspaceStates')[status])), rowExtra && rowExtra(p, title));
  }));
  if (!projects.length) list.append(h('li', { class: 'hint' }, t('noMatches')));
  if (focusedId) Array.from(list.querySelectorAll('button')).find(button => button.dataset.project === focusedId)?.focus();
  if (focusedDelete) Array.from(list.querySelectorAll('[data-delete]')).find(el => el.dataset.delete === focusedDelete)?.focus();
}
function renderSidebarProjects() {
  const query = $('sbSearch').value;
  const projects = orderedProjects(query);
  const shown = query.trim() ? projects : projects.slice(0, 5);
  showProjectRows($('sbProjects'), shown);
  loadProjectStates(shown);
}
function renderProjectCatalogue() {
  const status = $('workspaceProjectState').value;
  const projects = orderedProjects($('workspaceProjectSearch').value);
  const shown = projects.filter(p => !status || projectStatus(p) === status);
  if (PICK.on) showPickRows($('workspaceProjectList'), shown);
  else showProjectRows($('workspaceProjectList'), shown, rowDeleteControl);
  PICK.shown = shown.map(p => p.id);
  renderPickBar();
  loadProjectStates(projects);
}

/* ---------- deleting projects (the owner 2026-12-26) ----------
   The server does the deleting (DELETE, kept 30 days; POST .../undelete brings one back) and is the only judge of what may
   be deleted: a project with a build or a change in progress answers 409 and stays. */
const PICK = { on: false, ids: new Set(), shown: [] };
const DELETIONS_AT_ONCE = 3;
let deleting = false, undoable = [];
const fill = (key, values) => Object.entries(values).reduce((text, [name, value]) => text.split(`{${name}}`).join(value), t(key));
const nameOf = p => p.title || t('untitled');
// an input, not a <button>: a row keeps one button, the one that opens the project
function rowDeleteControl(p, title) {
  return h('input', { type: 'button', class: 'rowDelete', value: t('deleteRow'), 'data-delete': p.id,
    'aria-label': fill('deleteNamed', { t: title }), onclick: () => askAndDelete([p]) });
}
function showPickRows(list, projects) {
  const focused = list.contains(document.activeElement) ? document.activeElement.dataset.pick : null;
  list.replaceChildren(...projects.map(p => {
    const status = projectStatus(p);
    const box = h('input', { type: 'checkbox', 'data-pick': p.id, onchange: e => {
      if (e.target.checked) PICK.ids.add(p.id); else PICK.ids.delete(p.id);
      renderPickBar();
    } });
    box.checked = PICK.ids.has(p.id);
    return h('li', {}, h('label', { class: 'pickRow' }, box, h('span', { class: 'pickText' },
      h('span', { class: 'ttl', dir: 'auto' }, nameOf(p)), h('span', { class: `sbStatus is-${status}` }, t('workspaceStates')[status]))));
  }));
  if (!projects.length) list.append(h('li', { class: 'hint' }, t('noMatches')));
  if (focused) Array.from(list.querySelectorAll('[data-pick]')).find(el => el.dataset.pick === focused)?.focus();
}
function pickBar() {
  return h('div', { class: 'pickBar' },
    h('button', { type: 'button', id: 'pickToggle', class: 'ghost', 'aria-pressed': 'false', onclick: () => {
      PICK.on = !PICK.on; PICK.ids.clear(); renderProjectCatalogue();
    } }, t('selectProjects')),
    h('label', { id: 'pickAllRow', class: 'pickRow', hidden: true }, h('input', { type: 'checkbox', id: 'pickAll', onchange: e => {
      for (const id of PICK.shown) if (e.target.checked) PICK.ids.add(id); else PICK.ids.delete(id);
      renderProjectCatalogue();
    } }), h('span', {}, t('selectAllShown'))),
    h('button', { type: 'button', id: 'pickDelete', class: 'danger', hidden: true,
      onclick: () => askAndDelete(S.projects.filter(p => PICK.ids.has(p.id))) }));
}
function renderPickBar() {
  const toggle = $('pickToggle');
  if (!toggle) return;
  toggle.textContent = t(PICK.on ? 'selectDone' : 'selectProjects');
  toggle.setAttribute('aria-pressed', String(PICK.on));
  $('pickAllRow').hidden = $('pickDelete').hidden = !PICK.on;
  const chosen = PICK.shown.filter(id => PICK.ids.has(id)).length;
  $('pickAll').checked = chosen > 0 && chosen === PICK.shown.length;
  $('pickAll').indeterminate = chosen > 0 && chosen < PICK.shown.length;
  $('pickAll').disabled = deleting || !PICK.shown.length;
  $('pickDelete').textContent = fill('deleteSelected', { n: PICK.ids.size });
  $('pickDelete').disabled = deleting || !PICK.ids.size;
}
function confirmDeletion(targets) {
  const box = $('deleteDialog');
  $('deleteTitle').textContent = targets.length === 1 ? t('confirmOne') : fill('confirmMany', { n: targets.length });
  const names = targets.slice(0, 5).map(p => h('li', { dir: 'auto' }, nameOf(p)));
  if (targets.length > names.length) names.push(h('li', {}, fill('confirmMore', { n: targets.length - names.length })));
  $('deleteNames').replaceChildren(...names);
  const hidden = $('workspaceDialog').open && PICK.on ? targets.filter(p => !PICK.shown.includes(p.id)).length : 0;
  $('deleteHidden').textContent = fill('confirmHidden', { n: hidden });
  $('deleteHidden').hidden = !hidden;
  box.returnValue = '';                                   // Escape closes without a value: nothing is deleted
  box.showModal();
  $('deleteNo').focus();                                  // the safe choice first
  return new Promise(resolve => box.addEventListener('close', () => resolve(box.returnValue === 'delete'), { once: true }));
}
function showDeleteNotice(text, canUndo) {
  const notice = $('deleteNotice'), dialog = $('workspaceDialog');
  if (dialog.open) dialog.insertBefore(notice, $('workspaceDialogBody'));   // outside an open modal it could not be reached
  else document.body.append(notice);
  notice.hidden = false;
  $('deleteNoticeText').textContent = text;
  $('undoDeleteBtn').hidden = !canUndo;
  $('undoDeleteBtn').disabled = deleting;
}
function hideDeleteNotice() { $('deleteNotice').hidden = true; undoable = []; }
// At most DELETIONS_AT_ONCE requests at a time; every answer is counted.
// A request that got no usable answer (the connection dropped, or the server failed) may still have been carried out:
// the project's state is read again before anything is said about it. '' when it cannot be read either.
const unanswered = e => e.status === 0 || e.status >= 500;
async function stateNow(p) {
  try { return (await api(`/api/v28/projects/${encodeURIComponent(p.id)}/state`)).state || ''; }
  catch { return ''; }
}
// `reached` is the state a carried-out request leaves; `after` runs for every project that is in it.
async function eachProject(targets, request, reached, after) {
  const queue = [...targets], done = [], failed = [];
  const worker = async () => {
    for (let p = queue.shift(); p; p = queue.shift()) {
      try { await request(p); }
      catch (e) {
        const now = unanswered(e) ? await stateNow(p) : null;
        if (now !== reached) {
          const busy = e.status === 409 && e.detail && e.detail.error === 'project_busy';
          failed.push({ ...p, unknown: now === '', why: busy ? t('deleteBusy') : explain(e) });
          continue;
        }
      }
      if (after) await after(p);
      done.push(p);
    }
  };
  await Promise.all(Array.from({ length: DELETIONS_AT_ONCE }, worker));
  return { done, failed };
}
const failedList = failed => failed.map(p => `${nameOf(p)} (${p.why})`).join(', ');
// What is known not to have happened, and apart from it what nobody could check.
function saidFailures(failed, key) {
  const known = failed.filter(p => !p.unknown), unknown = failed.filter(p => p.unknown);
  return [known.length ? fill(key, { list: failedList(known) }) : '',
          unknown.length ? fill('unconfirmed', { list: unknown.map(nameOf).join(', ') }) : ''].filter(Boolean);
}
function redrawProjects() {
  renderProjects();
  if ($('workspaceDialog').open && $('workspaceProjectList')) renderProjectCatalogue();
}
async function forgetProject(id) {
  S.projects = S.projects.filter(p => p.id !== id);
  PICK.ids.delete(id);
  projectBuildStates.delete(id);
  if (S.projectId === id) await selectProject('');        // the new-project state: no address hash, no timer, no request for it
  projectDrafts.delete(id);
  redrawProjects();
}
async function deleteProjects(targets) {
  deleting = true; undoable = [];
  renderPickBar();
  showDeleteNotice(t('deletingProjects'), false);
  const result = await eachProject(targets, p => api(`/api/v28/projects/${encodeURIComponent(p.id)}`, { method: 'DELETE' }),
                                   'DELETED', p => forgetProject(p.id));
  deleting = false;
  if (!S.signedIn) return result;
  undoable = result.done;
  const said = [];
  if (result.done.length) said.push(result.done.length === 1 ? t('deletedOne') : fill('deletedMany', { n: result.done.length }));
  said.push(...saidFailures(result.failed, 'notDeleted'));
  redrawProjects();                                       // what failed is still listed and still selected
  showDeleteNotice(said.join(' '), undoable.length > 0);
  return result;
}
async function askAndDelete(targets) {
  if (deleting || !targets.length) return null;
  return await confirmDeletion(targets) ? deleteProjects(targets) : null;
}
async function undoDeletion() {
  if (deleting || !undoable.length) return;
  const targets = undoable;
  deleting = true; undoable = [];
  showDeleteNotice(t('restoring'), false);
  const result = await eachProject(targets, p => api(`/api/v28/projects/${encodeURIComponent(p.id)}/undelete`, { method: 'POST' }),
                                   'ACTIVE');
  try {
    const d = await api('/api/v28/projects');
    S.projects = (d.projects || []).filter(p => !p.archived_at && p.status !== 'ARCHIVED');
  } catch (e) { result.failed.push({ title: t('allProjects'), why: explain(e) }); }
  deleting = false;
  if (!S.signedIn) return;
  undoable = result.failed.filter(p => p.id);             // what did not come back can be asked for again
  redrawProjects();
  const said = [fill('restoredProjects', { n: result.done.length })];
  said.push(...saidFailures(result.failed, 'notRestored'));
  showDeleteNotice(said.join(' '), undoable.length > 0);
}
async function deleteOpenProject() {
  const project = S.projects.find(p => p.id === S.projectId);
  if (!project) return;
  $('projectMsg').textContent = ''; $('projectMsg').className = 'msg';
  const result = await askAndDelete([project]);
  if (!result) return;
  if (result.failed.length) { hideDeleteNotice(); $('projectMsg').textContent = result.failed[0].why; return; }
  $('projectDialog').close();
  showDeleteNotice($('deleteNoticeText').textContent, undoable.length > 0);
}
/* ---------- saved characters (the owner 2026-12-28): the drawings kept for the next games, seen and deleted ----------
   Offered only where the character library runs (/api/v28/me saved_characters). The list is what the store holds (GET
   /api/v28/me/characters); a card leaves the screen only when the server said its files are gone, and every other answer
   is followed by reading the list again. */
const CHARACTER_WORDS = {
  he: { savedCharacters: 'הדמויות שלי', charactersAbout: 'הדמויות שנשמרו מהמשחקים שלכם. רק אתם רואים אותן.', charactersLoading: 'טוען את הדמויות…',
    charactersEmpty: 'אין עדיין דמויות שמורות. דמות נשמרת כשהיא מצוירת למשחק שלכם.', charactersRetry: 'לנסות שוב', characterNoName: 'דמות בלי שם',
    characterNoPicture: 'אין תמונה להצגה', characterSavedOn: 'נשמרה ב־', characterNoMotions: 'אין תנועות שמורות', characterMotions: 'תנועות שמורות:',
    characterDelete: 'מחיקה', characterDeleteNamed: 'מחיקת הדמות', characterDeleteTitle: 'למחוק את הדמות', characterKeep: 'להשאיר', characterDeleteYes: 'למחוק',
    characterDeleteWhat: 'התמונה והתנועות שנשמרו לדמות יימחקו, ומשחקים הבאים לא ישתמשו בהן. משחקים שכבר נבנו ממשיכים לעבוד, כי הקבצים נמצאים בתוכם. אי אפשר לבטל את המחיקה. המשך של משחק קודם שהשתמש בדמות הזו עלול לשמור אותה שוב, והמשחק ההוא שומר עותק משלו.',
    characterDeleting: 'מוחק…', characterDeleted: 'הדמות נמחקה.', characterUnconfirmed: 'לא ידוע אם הדמות נמחקה. הרשימה נטענה מחדש.',
    characterKinds: { hero: 'גיבור', enemy: 'אויב', boss: 'בוס', npc: 'דמות משנה' },
    characterMotionNames: { idle: 'עמידה', walk: 'הליכה', run: 'ריצה', jump: 'קפיצה', crouch: 'התכופפות', block: 'חסימה', 'strike-a': 'מכה 1', 'strike-b': 'מכה 2', attack: 'תקיפה', special: 'מהלך מיוחד', hit: 'ספיגת פגיעה', win: 'ניצחון', fall: 'נפילה', 'get-up': 'קימה' } },
  en: { savedCharacters: 'My characters', charactersAbout: 'The characters kept from your games. Only you see them.', charactersLoading: 'Loading your characters…',
    charactersEmpty: 'No saved characters yet. A character is kept when it is drawn for your game.', charactersRetry: 'Try again', characterNoName: 'Unnamed character',
    characterNoPicture: 'No picture to show', characterSavedOn: 'Saved on', characterNoMotions: 'No saved motions', characterMotions: 'Saved motions:',
    characterDelete: 'Delete', characterDeleteNamed: 'Delete the character', characterDeleteTitle: 'Delete the character', characterKeep: 'Keep it', characterDeleteYes: 'Delete',
    characterDeleteWhat: 'The picture and the motions kept for this character will be deleted, and later games will not use them. Games already built keep working, because the files are inside them. This cannot be undone. Continuing an earlier game that used this character may save it again, and that game keeps its own copy.',
    characterDeleting: 'Deleting…', characterDeleted: 'The character was deleted.', characterUnconfirmed: 'It is not known whether the character was deleted. The list was loaded again.',
    characterKinds: { hero: 'Hero', enemy: 'Enemy', boss: 'Boss', npc: 'Side character' },
    characterMotionNames: { idle: 'standing', walk: 'walk', run: 'run', jump: 'jump', crouch: 'crouch', block: 'block', 'strike-a': 'strike 1', 'strike-b': 'strike 2', attack: 'attack', special: 'special move', hit: 'taking a hit', win: 'win', fall: 'fall', 'get-up': 'getting up' } },
  ar: { savedCharacters: 'شخصياتي', charactersAbout: 'الشخصيات المحفوظة من ألعابكم. أنتم فقط ترونها.', charactersLoading: 'جارٍ تحميل الشخصيات…',
    charactersEmpty: 'لا توجد شخصيات محفوظة بعد. تُحفظ الشخصية عندما تُرسم للعبتكم.', charactersRetry: 'المحاولة مرة أخرى', characterNoName: 'شخصية بلا اسم',
    characterNoPicture: 'لا توجد صورة للعرض', characterSavedOn: 'حُفظت في', characterNoMotions: 'لا توجد حركات محفوظة', characterMotions: 'الحركات المحفوظة:',
    characterDelete: 'حذف', characterDeleteNamed: 'حذف الشخصية', characterDeleteTitle: 'حذف الشخصية', characterKeep: 'إبقاؤها', characterDeleteYes: 'حذف',
    characterDeleteWhat: 'ستُحذف الصورة والحركات المحفوظة لهذه الشخصية، ولن تستخدمها الألعاب القادمة. الألعاب التي بُنيت تستمر في العمل لأن الملفات موجودة داخلها. لا يمكن التراجع عن الحذف. مواصلة لعبة سابقة استخدمت هذه الشخصية قد تحفظها من جديد، وتلك اللعبة تحتفظ بنسختها الخاصة.',
    characterDeleting: 'جارٍ الحذف…', characterDeleted: 'حُذفت الشخصية.', characterUnconfirmed: 'لا يُعرف إن كانت الشخصية قد حُذفت. أُعيد تحميل القائمة.',
    characterKinds: { hero: 'بطل', enemy: 'عدو', boss: 'زعيم', npc: 'شخصية ثانوية' },
    characterMotionNames: { idle: 'وقوف', walk: 'مشي', run: 'ركض', jump: 'قفز', crouch: 'انحناء', block: 'صد', 'strike-a': 'ضربة 1', 'strike-b': 'ضربة 2', attack: 'هجوم', special: 'حركة خاصة', hit: 'تلقي ضربة', win: 'فوز', fall: 'سقوط', 'get-up': 'نهوض' } },
};
for (const [lang, words] of Object.entries(CHARACTER_WORDS)) Object.assign(T[lang], words);
let charactersAsked = 0;          // a list that answers after another screen was opened draws nothing
let characterFailure = null;          // of a deletion whose answer arrived after its screen was closed
const charactersOpen = asked => asked === charactersAsked && $('workspaceDialog').open && Boolean($('characterList'));
const characterName = c => c.name || t('characterNoName');
const charactersSaid = err => (err && err.detail && err.detail.messages && err.detail.messages[S.lang]) || explain(err);
const characterFailed = err => (err.status === 0 ? t('characterUnconfirmed') : charactersSaid(err));
function characterStatus(text, bad) {
  const line = $('characterStatus');
  line.textContent = text; line.hidden = !text; line.className = bad ? 'msg' : 'hint';
}
function characterCard(c) {
  const picture = () => h('div', { class: 'characterNoPicture' }, t('characterNoPicture'));
  const img = c.has_picture ? h('img', { src: `/api/v28/me/characters/${encodeURIComponent(c.id)}/picture`, alt: characterName(c), loading: 'lazy',
    onerror: e => e.target.replaceWith(picture()) }) : picture();
  const names = t('characterMotionNames');
  return h('li', { class: 'characterCard', 'data-character': c.id }, img,
    h('strong', { dir: 'auto' }, characterName(c)),
    t('characterKinds')[c.kind] ? h('span', {}, t('characterKinds')[c.kind]) : null,
    c.saved_at ? h('span', {}, `${t('characterSavedOn')} ${new Date(c.saved_at).toLocaleDateString(locale())}`) : null,
    h('span', { class: 'characterMotions' }, c.motions.length ? `${t('characterMotions')} ${c.motions.map(m => names[m] || m).join(', ')}` : t('characterNoMotions')),
    h('button', { type: 'button', class: 'danger', 'aria-label': `${t('characterDeleteNamed')} ${characterName(c)}`, onclick: () => deleteCharacter(c) }, t('characterDelete')));
}
async function loadCharacters() {
  const asked = ++charactersAsked;
  const list = $('characterList');
  list.replaceChildren();
  $('characterEmpty').hidden = true; $('characterRetry').hidden = true;
  $('characterLoading').hidden = false;
  let characters;
  try { characters = (await api('/api/v28/me/characters')).characters; }
  catch (e) {
    if (!charactersOpen(asked)) return;
    $('characterLoading').hidden = true; $('characterRetry').hidden = false;
    characterStatus(charactersSaid(e), true);
    return;
  }
  if (!charactersOpen(asked)) return;
  $('characterLoading').hidden = true;
  $('characterEmpty').hidden = characters.length > 0;
  list.replaceChildren(...characters.map(characterCard));
  if (characterFailure) { characterStatus(characterFailed(characterFailure), true); characterFailure = null; }
}
function characterScreen(body) {
  body.replaceChildren(
    h('p', {}, t('charactersAbout')),
    h('p', { id: 'characterStatus', role: 'alert', hidden: true }),
    h('p', { id: 'characterLoading', role: 'status' }, t('charactersLoading')),
    h('p', { id: 'characterEmpty', hidden: true }, t('charactersEmpty')),
    h('button', { type: 'button', id: 'characterRetry', class: 'ghost', hidden: true, onclick: () => { characterStatus(''); loadCharacters(); } }, t('charactersRetry')),
    h('ul', { id: 'characterList', class: 'characterGrid' }));
}
function confirmCharacter(c) {
  const box = $('characterDialog');
  $('characterDeleteTitle').textContent = `${t('characterDeleteTitle')} "${characterName(c)}"?`;
  box.returnValue = '';                                   // Escape closes without a value: nothing is deleted
  box.showModal();
  $('characterKeep').focus();                             // the safe choice first
  return new Promise(resolve => box.addEventListener('close', () => resolve(box.returnValue === 'delete'), { once: true }));
}
async function deleteCharacter(c) {
  if (!await confirmCharacter(c)) return;
  const asked = charactersAsked;
  const buttons = () => $('characterList').querySelectorAll('button');
  buttons().forEach(b => { b.disabled = true; });         // one deletion at a time
  characterStatus(t('characterDeleting'));
  let failed = null;
  try { await api(`/api/v28/me/characters/${encodeURIComponent(c.id)}`, { method: 'DELETE' }); }
  catch (e) { failed = e; }
  if (!charactersOpen(asked)) {
    if (!failed) return;
    characterFailure = failed;                            // said when the screen is opened again, or now if it already is
    if ($('workspaceDialog').open && $('characterList')) await loadCharacters();
    return;
  }
  if (!failed) {
    Array.from($('characterList').children).find(li => li.dataset.character === c.id)?.remove();
    $('characterEmpty').hidden = $('characterList').children.length > 0;
    buttons().forEach(b => { b.disabled = false; });
    characterStatus(t('characterDeleted'));
    return;
  }
  characterStatus(characterFailed(failed), true);
  await loadCharacters();                                 // what is left, as the server has it
}
function openWorkspaceDialog(view) {
  closeSidebarMobile();
  const body = $('workspaceDialogBody');
  $('workspaceDialogTitle').textContent = t(view);
  if (view === 'allProjects') {
    PICK.on = false; PICK.ids.clear();
    body.replaceChildren(
      h('input', { id: 'workspaceProjectSearch', type: 'search', 'aria-label': t('searchProjects'),
        placeholder: t('searchProjects'), value: $('sbSearch').value, oninput: renderProjectCatalogue }),
      h('button', { type: 'button', class: 'workspaceNew', onclick: () => {
        $('workspaceDialog').close();
        openNewProject();
      } }, t('newProject')),
      h('label', {}, t('workspaceStatusFilter'), h('select', { id: 'workspaceProjectState', onchange: renderProjectCatalogue },
        h('option', { value: '' }, t('workspaceAllStates')),
        Object.entries(t('workspaceStates')).map(([value, label]) => h('option', { value }, label)))),
      pickBar(),
      h('ul', { id: 'workspaceProjectList', class: 'sbList' }));
    renderProjectCatalogue();
  } else if (view === 'savedCharacters') {
    characterScreen(body);
  } else if (view === 'workspaceTemplates') {
    body.replaceChildren(...t('workspaceTemplateList').map(([name, prompt]) =>
      h('button', { type: 'button', class: 'ghost', onclick: () => {
        $('workspaceDialog').close();
        openNewProject(null, prompt);
      } }, name)));
  } else {
    body.replaceChildren(h('p', {}, t('workspaceDomainsNote')));
  }
  $('workspaceDialog').showModal();
  $('workspaceProjectSearch')?.focus();
  if (view === 'savedCharacters') loadCharacters();
}
async function createProject(title) {
  const p = await api('/api/v28/projects', { method: 'POST', body: { title: title || t('untitled') } });
  S.projectId = p.id;
  S.createdProject = p.id;            // submitChat asks whether the customer is still in it
  await loadProjects();
  // A new project starts with an empty conversation (selectProject cleared the
  // box before loading); never clear again here -- the user may already be typing.
  $('chatInput').focus();
}
// A new project is an empty conversation, as in every product of its kind (the owner, 2026-11-22): no name is asked.
// The first message creates the project and names it; the name can be changed later under "Options". An idea from
// "Ideas to start" is written into the box for the customer to read, change and send.
async function openNewProject(_event, prompt = '') {
  closeSidebarMobile();
  if ($('workspaceDialog').open) $('workspaceDialog').close();
  await selectProject('');
  if (typeof prompt === 'string' && prompt) { $('chatInput').value = prompt; autoGrow(); }
  if (prompt) voiceReplaced();
  $('chatInput').focus();
}
// The project's name, from the customer's first message: its first phrase without "I want", at most 40 characters.
const TITLE_LEADS = [/^(אני\s+)?(רוצה|צריך|צריכה|מחפש|מחפשת)\s+/, /^(תבנו|בנו|תעשו|עשו)\s+לי\s+/,
  /^i\s+(want|need|would like)\s+(to\s+have\s+)?/i, /^(please\s+)?(build|make|create)\s+(me\s+)?/i];
// A request written as a form ("field: value" lines, the owner 2026-12-28: his game was named after the label of "name of the game: ...") is named by the VALUE of its first line.
// Structural only, no list of labels: at least two such lines, and the first line is one of them.
const FIELD_LINE = /^[^:\n]{1,30}:[ \t]+(\S.*)$/;
function fieldValue(text) {
  const lines = String(text || '').split('\n').map(line => line.trim()).filter(Boolean);
  const first = lines.length ? lines[0].match(FIELD_LINE) : null;
  return first && first[1].length <= 60 && lines.filter(line => FIELD_LINE.test(line)).length >= 2 ? first[1] : null;
}
function titleFrom(text) {
  let one = String(fieldValue(text) || text || '').replace(/\s+/g, ' ').trim();
  for (const lead of TITLE_LEADS) one = one.replace(lead, '');
  one = (one.split(/[,.;:!?\n]/)[0] || '').trim();
  if (!one) return t('untitled');
  if (one.length <= 40) return one;
  const cut = one.slice(0, 40), space = cut.lastIndexOf(' ');
  return `${space > 20 ? cut.slice(0, space) : cut}…`;
}
async function selectProject(id) {
  Object.values(S.timers).forEach(clearTimeout); S.timers = {};
  if (S.lastShownProject !== id) voiceDrop();
  if (S.lastShownProject && S.lastShownProject !== id) {
    const draft = $('chatInput').value;
    const sending = S.inFlight && S.inFlight.project === S.lastShownProject && S.inFlight.text === draft.trim();
    if (draft && !sending) projectDrafts.set(S.lastShownProject, draft);
    else projectDrafts.delete(S.lastShownProject);
  }
  S.projectId = id || ''; writeProjectLink(S.projectId);
  syncProfilePrompt();                                  // the name prompt shows only outside a project
  S.buildCard = null; S.buildCardKey = '';
  S.plan = null; S.build = null; S.usedApproval = null; S.buildAdmissionError = ''; S.preview = null; S.previewId = null; S.mod = null; S.versions = []; S.newBuildOpen = false;
  S.langPicked = false; S.pick = null; S.disc = null; S.editQ = null; S.editDraft = null; S.chatRetry = null; S.answerRetry = null; S.chat = null; S.convLang = null; S.olderLoaded = []; S.olderHistory = null; S.olderBound = null; S.arch = null; S.tasks = null; S.tab = null;
  if (S.projectId !== S.lastShownProject) { $('chatInput').value = projectDrafts.get(S.projectId) || ''; autoGrow(); $('followup').value = ''; $('composerMsg').textContent = ''; }
  S.lastShownProject = S.projectId;
  if (!$('chatInput').value && voiceDraftFor(S.projectId) && !voiceSending(S.projectId)) { $('chatInput').value = voiceDraftFor(S.projectId); autoGrow(); }   // dictated, not yet sent
  $('planPanel').hidden = true; $('progressPanel').hidden = true;
  Object.assign(S, {proposal:null, proposalUndo:null, proposalOpen:null, proposalWindows:null, proposalLoad:null, planRequest:null});
  $('versionNotice').textContent = '';
  window.VE?.setPane('chat');
  resetBuildPanel();
  S.lastChange = null;
  if (window.VE) VE.reset();
  applyLang();
  if (!S.projectId) return;
  await loadVersions();
  await restoreMod();
  await restoreConversation();
  await restoreBuild();
}
/* Michael 2026-11-13 (production, a new project "מאפייה"): the build tab showed the live log of ANOTHER project's
   run from the night before. The server reads every build by project; the stale lines were the previous project's
   DOM, never cleared on a project switch, and a slow response for the previous project could still land after the
   switch. Every panel is cleared on a switch, and a response for another project is dropped. */
function resetBuildPanel() {
  for (const id of ['track', 'taskBoard', 'liveLogList']) $(id).replaceChildren();
  $('buildMsg').textContent = ''; $('buildMsg').className = 'msg';
  $('buildControls').hidden = true; $('liveLog').hidden = true;
}
const stillOn = project => S.projectId === project;
// A build that is still queued/running survives a reload: its track, live log
// and stop button come back (directive 2026-10-09 §12).
async function restoreBuild() {
  const project = S.projectId;
  try {
    const d = await api(`/api/v28/projects/${pid()}/builds/latest`);
    if (!stillOn(project)) return;
    const b = d && d.build;
    if (!S.build && d && 'build' in d) rememberBuildState(b ? b.status : 'none');
    if (d && d.used_approval) { S.usedApproval = d.used_approval; renderChat(); if (S.plan) renderPlan(); }
    if (!b || S.build) { renderLog(); return; }
    if (isTerminal(b.status)) {
      // 2026-11-09: a finished build (its result, failure reason and the founder's draft) is shown again after a
      // reload instead of disappearing. Read once; no polling and no automatic preview start.
      const full = await api(`/api/v28/projects/${pid()}/builds/${encodeURIComponent(b.build_id)}`);
      if (S.build || !stillOn(project)) return;
      S.build = { id: b.build_id, ...full };
      await pollEvents();
      renderTrack(); renderEvidence(); renderPlan(); renderChat();          // the chat's approval button depends on how this build ended
      return;
    }
    S.build = { id: b.build_id, status: b.status, phase: '', evidence: {} };
    renderTrack(); renderPlan(); pollBuild();
  } catch (e) { /* older server: nothing to restore */ }
}

/* ---------- plan + quote ---------- */
/* ---------- discovery conversation (directive 2026-10-09 §4-5) ---------- */
const newKey = () => (crypto.randomUUID ? crypto.randomUUID() : String(Date.now()) + Math.random()).slice(0, 60);
const discPath = () => `/api/v28/projects/${pid()}/discovery`;
/* The old "describe + choose a mode" composer is replaced by the conversation
   (Unified Conversation OS): the supervisor decides how many questions to ask. */
// warehouse 113 (owner 2026-11-16): "update the plan" either moves on (the plan is requested) or says what is still
// missing, by name -- never a silent return to the tab.
function stillMissingLine(disc) {
  if (!disc || disc.complete) return '';
  const names = (disc.questions || []).map(q => q.text).filter(Boolean);
  return names.length ? `${t('stillMissing')}: ${names.join(' · ')}` : t('stillMissingNone');
}
async function sendAnswers(answers, { editing = false } = {}) {
  if(S.updatingAnswers)return;
  const retrySignature=JSON.stringify([S.projectId,S.disc.brief.revision,answers]);
  if(!S.answerRetry || S.answerRetry.signature!==retrySignature)S.answerRetry={signature:retrySignature,key:newKey()};
  const msg = $('discMsg'); if (msg) msg.textContent = '';
  try {
    S.updatingAnswers = true;
    if($('updateBriefBtn'))$('updateBriefBtn').disabled=true;
    // Edits made in the requirements panel go through the same conversation,
    // so the project history records them (the brief stays the source of truth).
    if (S.chat && S.chat.fallback) {
      S.disc = await api(`${discPath()}/answers?lang=${S.lang}`, { method: 'POST',
        body: { revision: S.disc.brief.revision, answers, request_key: S.answerRetry.key } });
      renderChat();
    } else {
      applyConversation(await api(`/api/v28/projects/${pid()}/conversation?${convLangQuery()}`, { method: 'POST',
        body: { answers, brief_revision:S.disc.brief.revision, request_key: S.answerRetry.key } }));
    }
    S.answerRetry=null;
    S.editQ = null; if (editing) S.editDraft = null; S.plan = null; renderPlan();
    renderDiscovery();
    if (S.disc.complete) await requestBriefPlan();
    else { openTab('req'); const m = $('discMsg'); if (m) m.textContent = stillMissingLine(S.disc); }   // warehouse 113
  } catch (e) {
    if (e.status === 409) { try { S.disc = await api(`${discPath()}?lang=${S.lang}`); renderDiscovery(); } catch { /* keep message */ } }
    const m = $('discMsg'); if (m) m.textContent = explain(e);
  } finally { S.updatingAnswers = false; if($('updateBriefBtn'))$('updateBriefBtn').disabled=false; }
}
function beginBriefEdit() {
  if (!S.disc) return;
  S.editDraft = S.editDraft || {};
  S.editQ = null;
  renderDiscovery(); openTab('req');
}
// "I did not ask for this" / "bring back" (owner approval 2026-12-21). The server records it in the brief (the next revision) and
// answers with the plan recomputed by the same code as the plan request, so the price and the blocks are the server's. The
// brief is read again so the next edit, answer or approval carries the new revision.
async function dismissCapability(key, action) {
  const project = S.projectId, p = S.plan;
  if (!p || !p.brief_revision || !S.disc) return;
  const say = text => { const m = $('dismissMsg'); if (m) m.textContent = text; };
  say(t('dismissSaving'));
  document.querySelectorAll('.dismissBtn, .restoreBtn').forEach(b => { b.disabled = true; });
  try {
    const plan = await api(`/api/v28/projects/${pid()}/capability-dismissals?lang=${S.lang}`, { method: 'POST',
      body: { brief_revision: p.brief_revision, key, action } });
    if (!stillOn(project)) return;
    S.disc = await api(`${discPath()}?lang=${S.lang}`);
    if (!stillOn(project)) return;
    S.plan = plan; S.planRequest = null;
    await loadProposal();
    if (!stillOn(project)) return;
    renderDiscovery(); renderPlan(); renderTrack();
    // what happened and what to do, in plain words (owner approval 2026-12-21): the price changed, and a spec that was approved needs its one tap again
    const d = plan.dismissal || {};
    { const m = $('dismissMsg'); if (m) m.className = 'msg ok'; }       // what happened is good news, not an error
    const approveAgain = (plan.blockers || []).some(b => ['spec_not_approved', 'plan_not_verified', 'brief_stale'].includes(b.code));
    say((d.action === 'restore' ? t('dismissRestored') : t('dismissRemoved'))(d.name || '') + (approveAgain ? t('dismissApproveAgain') : plan.can_build ? t('dismissReady')
      : plan.blocked_reason && plan.blocked_reason.message ? t('dismissStillBlocked') + plan.blocked_reason.message : ''));
  } catch (e) {
    if (!stillOn(project)) return;
    const code = e instanceof ApiError && e.detail ? e.detail.error : '';
    let words = code === 'capability_still_needed' ? t('dismissStillNeeded') : t('dismissFailed');
    if (e instanceof ApiError && e.detail && typeof e.detail.message === 'string' && e.detail.message && e.status === 409) words = e.detail.message;   // the server's words, in the customer's language
    if (e instanceof ApiError && e.status === 409 && (code === 'brief_stale' || code === 'plan_refresh_failed')) {
      // the request changed in the meantime (another tab, the chat): take the NEW revision and its plan, so the next tap carries it (review of #878, S2)
      try {
        S.disc = await api(`${discPath()}?lang=${S.lang}`);
        S.plan = null; S.planRequest = null;
        await requestBriefPlan(true);
      } catch { renderPlan(); }
    } else renderPlan();
    say(words);
  }
}
async function requestBriefPlan(open = true) {
  if (!S.disc || !S.disc.complete) return;
  const request = {};
  const briefRevision = S.disc.brief.revision;
  S.planRequest = request;
  const current = () => S.planRequest === request && S.disc?.brief?.revision === briefRevision;
  try {
    const plan = await api(`/api/v28/projects/${pid()}/build-contracts?lang=${S.lang}`, { method: 'POST',
      body: { prompt: S.disc.prompt, brief_revision: briefRevision } });
    if (!current()) return;
    S.plan = plan;
    // 2026-11-09: the background quote fetched while a project opens (open=false) resolved AFTER restoreBuild()
    // and wiped the queued/running build from the screen. Only a plan the user asked for replaces a finished build;
    // a queued or running build always stays.
    if (open === true && (!S.build || isTerminal(S.build.status))) S.build = null;
    await loadProposal();
    if (!current()) return;
    renderDiscovery(); renderPlan(); renderTrack(); if (open === true) openTab('plan');
  } catch (e) {
    const message = $('discMsg');
    if (current() && message) message.textContent = explain(e);
  }
}
// The owner's colours question (2026-12-16) showed the word "category" in the answer box and in the "no preference" option: the server's value for
// "by the type of business" is an internal token, never words. What the box SHOWS is the option's label; what is SENT stays the stored value: the box
// keeps it in data-raw, and collectAnswers sends it as long as the shown words were not edited (so an unchanged form sends nothing new, review of #786).
// Only a value that is one of THIS question's own options is translated; whatever the customer wrote is shown and sent exactly as written.
function optionLabel(q, v) { const o = ((q && q.options) || []).find(x => x.value === v); return o ? o.label : ''; }
function shownAnswer(q, v) { return (v && v !== '__delegate__') ? (optionLabel(q, v) || String(v)) : ''; }
function shownRecommended(q) {
  const v = q.recommended;
  if (!v) return '';
  return q.kind === 'choice' ? optionLabel(q, v) : (optionLabel(q, v) || String(v));
}
function questionCard(q, current) {
  const name = `q_${q.id}`;
  const chosen = current !== undefined ? current : (q.suggested || '');
  const kids = [h('legend', {}, q.text), h('p', { class: 'hint' }, t('why') + q.why)];
  if (q.id === 'font') {
    const fonts = {heebo:'Heebo', assistant:'Assistant', rubik:'Rubik', system:'system-ui'};
    const picker = h('details', {class:'fontPicker'}, h('summary', {}, (q.options.find(o => o.value === chosen) || {}).label || t('delegate')));
    const list = h('div', {class:'fontOptions'});
    for (const o of q.options) {
      const sample = h('span', {class:`fontSample font-${o.value}`}, t('fontSample'));
      const note = h('small', {class:'hint'}, o.value === 'system' ? '' : t('fontUnavailable'));
      const input = h('input', {type:'radio',name,value:o.value,checked:o.value===chosen,
        onchange:()=>{picker.querySelector('summary').textContent=o.label;}});
      list.append(h('label', {class:'opt fontOption'}, input, h('span', {}, o.label, sample, note)));
      if (o.value !== 'system' && document.fonts) document.fonts.load(`16px "${fonts[o.value]}"`).then(loaded=>{
        if(loaded.length){note.textContent='';sample.classList.add('loaded');}
      }).catch(()=>{});
    }
    picker.append(list); kids.push(picker);
  } else if (q.kind === 'choice') {
    for (const o of q.options) {
      kids.push(h('label', { class: 'opt' }, h('input', { type: 'radio', name, value: o.value, checked: o.value === chosen }),
        h('span', {}, o.label, (q.suggested === o.value && current === undefined) ? h('small', {}, ' ' + t('suggestedFromRequest')) : null)));
    }
  } else {
    const box = h('textarea', { name, rows: 2, maxlength: 2000, placeholder: q.id === 'color' ? t('colourExample') : shownRecommended(q) }, shownAnswer(q, chosen));
    box.dataset.raw = chosen && chosen !== '__delegate__' ? chosen : ''; box.dataset.shown = shownAnswer(q, chosen);
    kids.push(box);
  }
  if (q.delegable) {
    const rec = shownRecommended(q);
    kids.push(h('label', { class: 'opt delegate' }, h('input', { type: 'radio', name: q.kind === 'choice' ? name : `${name}_d`, value: '__delegate__', checked:chosen==='__delegate__' }),
      h('span', {}, t('delegate'), rec ? h('small', {}, ' ' + t('delegateWill')(rec)) : null)));
  }
  return h('fieldset', { class: 'question', 'data-q': q.id, 'data-kind': q.kind, 'data-delegable': q.delegable ? '1' : '' }, kids);
}
function collectAnswers(root, { skip = false } = {}) {
  const answers = {}; const missing = [];
  for (const fs of root.querySelectorAll('fieldset.question')) {
    const id = fs.dataset.q;
    let v = '';
    if (fs.dataset.kind === 'choice') {
      const c = fs.querySelector('input[type=radio]:checked'); v = c ? c.value : '';
    } else {
      const d = fs.querySelector(`input[name="q_${id}_d"]:checked`);
      const box = fs.querySelector('textarea');
      v = d ? '__delegate__' : (box.value || '').trim();
      if (!d && box.dataset.raw && v === (box.dataset.shown || '').trim()) v = box.dataset.raw;      // the shown words were not edited: the stored value stands
    }
    if (skip && fs.dataset.delegable) v = '';
    if (!v && !fs.dataset.delegable) missing.push(fs.querySelector('legend').textContent);
    answers[id] = v;
  }
  return { answers, missing };
}
function renderDiscovery() {
  const panel = $('discoveryPanel'); const d = S.disc;
  if (!d) { panel.hidden = true; return; }
  panel.hidden = false;
  const kids = [h('h2', {}, t('discTitle')),
    h('p', { class: 'hint' }, t('discProgress')(d.progress.answered, d.progress.remaining))];
  const editing = S.editDraft !== null && S.editDraft !== undefined;
  if (editing) {
    const form = h('form', { class: 'qgroup', onsubmit: e => { e.preventDefault();
      const { answers, missing } = collectAnswers(form);
      if (missing.length) { $('discMsg').textContent = t('needAnswer')(missing[0]); return; }
      const changes=Object.fromEntries(Object.entries(answers).filter(([k,v])=>{
        const old=d.answered.find(a=>a.id===k);return !old || v!==old.value;
      }));
      if(Object.keys(changes).length) sendAnswers(changes,{editing:true});
      else {S.editDraft=null;renderDiscovery();requestBriefPlan(true);} } },
      h('p', {class:'hint'}, t('draftNote')),
      ...d.answered.map(a=>questionCard(a, Object.hasOwn(S.editDraft,a.id)?S.editDraft[a.id]:a.value)),
      h('div', { class: 'row draftActions' }, h('button', { id:'updateBriefBtn',type: 'submit' }, t('updateDraft')),
        h('button', { type: 'button', class: 'ghost', onclick: () => { S.editDraft = null; renderDiscovery(); openTab(S.plan?'plan':'req'); } }, t('cancel'))));
    const remember=()=>{S.editDraft=collectAnswers(form).answers;};
    form.addEventListener('input',remember);form.addEventListener('change',remember);
    kids.push(form);
  } else if (!d.complete && d.questions.length && (!S.chat || S.chat.fallback)) {
    const form = h('form', { class: 'qgroup', onsubmit: e => { e.preventDefault();
      const { answers, missing } = collectAnswers(form);
      if (missing.length) { $('discMsg').textContent = t('needAnswer')(missing[0]); return; }
      sendAnswers(answers); } },
      h('h3', {}, d.group_title), ...d.questions.map(q => questionCard(q)),
      h('div', { class: 'row' }, h('button', { type: 'submit' }, t('next')),
        h('button', { type: 'button', class: 'ghost', onclick: () => {
          const { answers, missing } = collectAnswers(form, { skip: true });
          if (missing.length) { $('discMsg').textContent = t('needAnswer')(missing[0]); return; }
          sendAnswers(answers); } }, t('skipGroup'))),
      h('p', { class: 'hint' }, t('pauseNote')));
    kids.push(form);
  } else if (d.complete) {
    kids.push(h('p', { class: 'msg ok' }, t('discDone')));
    if (!S.plan) kids.push(h('div', { class: 'row' }, h('button', { onclick: () => requestBriefPlan(true) }, t('showSummary'))));
  }
  if (d.answered.length) {
    kids.push(h('details', { class: 'decided', open: d.complete && !S.plan ? true : null }, h('summary', {}, t('decided')),
      h('ul', { class: 'answers' }, d.answered.map(a => h('li', {},
        h('span', { class: 'q' }, a.text), h('b', {}, a.value_label),
        h('span', { class: `pill ${a.source === 'answer' ? 'ok' : 'muted'}` }, t(`src_${a.source}`)),
        h('button', { type: 'button', class: 'ghost', onclick: beginBriefEdit }, t('change')))))));
  }
  kids.push(h('p', { class: 'msg', id: 'discMsg', role: 'alert' }));
  panel.replaceChildren(...kids);
}
function pill(status) {
  const cls = { LIVE: 'ok', SELF_CONTAINED: 'ok', PRICED: 'ok', PARTIAL: 'warn', UNKNOWN: 'warn', NOT_CONFIGURED: 'bad', BLOCKED: 'bad', NOT_AUTHORIZED: 'bad' }[status] || 'muted';
  return h('span', { class: `pill ${cls}` }, t(`st_${status}`) || status || '—');
}
const money = v => (v === null || v === undefined) ? t('costUnknown') : `$${Number(v).toFixed(2)}`;
function renderWorkspaceHeader() {
  const build = S.build?.status?.toLowerCase();
  const code = build === 'ready' ? 'ready' : build === 'failed' ? 'failed' : build && !isTerminal(build) ? 'building' : build === 'cancelled' ? 'cancelled' : null;
  const state = code ? t('workspaceStates')[code] : S.plan?.can_build ? t('workspaceWait') : t('workspaceDraft');
  const estimate = proposalPrice(S.proposal?.price);
  const chip = $('workspaceProjectChip');
  chip.hidden = !S.projectId;
  chip.dataset.state = code || 'draft';
  chip.textContent = estimate ? `${state} · ${t('workspaceCost')} ${estimate.amount}` : state;
}

function renderProjectReadiness() {
  renderWorkspaceHeader();
  const strip = $('projectReadiness');
  if (!strip) return;
  strip.hidden = !S.projectId;
  if (!S.projectId) return;
  const p = S.plan;
  const { mode, label } = readinessView(S.build, p);
  strip.className = 'projectReadiness ' + mode;
  strip.replaceChildren(h('span', { class:'readinessLabel' }, label),
    h('button', { type:'button', onclick: () => openTab(p ? 'plan' : 'req') }, t('readinessDetails')));
}
// Michael 2026-11-14 (butcher): after a successful build the strip said "לא ניתן להתחיל בבנייה כרגע: <reason>" in
// red beside "הבנייה הסתיימה בהצלחה". The refusal is about ANOTHER build: it is said so, and never in the failure colour.
function readinessView(build, p) {
  const busy = build && !isTerminal(build.status);
  const built = !busy && build && String(build.status).toLowerCase() === 'ready';
  // 79: a blocked build names its ONE reason (server-chosen from a closed list), never only the generic line.
  const why = p && !p.can_build && p.blocked_reason ? p.blocked_reason.message : '';
  if (built) {
    return { mode: 'built', label: why ? `${t('readinessBuilt')}. ${t('readinessNextBlocked')}: ${why}` : t('readinessBuilt') };
  }
  const mode = busy ? 'running' : !p ? 'unknown' : p.can_build ? 'ready' : 'blocked';
  const label = busy ? t('readinessRunning') : !p ? t('readinessUnknown') :
    p.can_build ? t('readinessReady') : (why ? `${t('readinessBlocked')}: ${why}` : t('readinessBlocked'));
  return { mode, label };
}
/* ---------- first agent: the proposal card (docs/spec/first-agent.md 1, 7) ---------- */
const proposalPath = () => `/api/v28/projects/${pid()}/proposal`;
async function loadProposal() {
  const load = {};
  S.proposalLoad = load;
  let proposal;
  try { proposal = await api(proposalPath()); } catch { proposal = null; }
  if (S.proposalLoad !== load) return;
  S.proposal = proposal;
  renderWorkspaceHeader();
}
// The price line: always shown, always an estimate (Michael 2026-11-15: the price never blocks).
function proposalPrice(price) {
  if (!price || typeof price.amount_ils !== 'number') return null;
  return { amount: `${price.amount_ils} ₪`, label: t('propEstimate'), basis: price.basis || '' };
}
async function proposalEdit(op, key, value) {
  const pr = S.proposal; if (!pr) return;
  const project = S.projectId;
  try {
    const out = await api(`${proposalPath()}/edit`, { method: 'POST', body: { revision: pr.revision, op, key, value } });
    if (!stillOn(project)) return;
    S.proposal = out.proposal; S.proposalUndo = out.undo; S.proposalOpen = null;
    S.plan = null; await requestBriefPlan(true);            // a new structure is a new fingerprint: a new plan
  } catch (e) { const m = $('propMsg'); if (m) m.textContent = explain(e); }
}
async function proposalUndo() {
  if (!S.proposalUndo) return;
  const project = S.projectId;
  try {
    const out = await api(`${proposalPath()}/undo`, { method: 'POST', body: { undo: S.proposalUndo } });
    if (!stillOn(project)) return;
    S.proposal = out.proposal; S.proposalUndo = null;
    S.plan = null; await requestBriefPlan(true);
  } catch (e) { const m = $('propMsg'); if (m) m.textContent = explain(e); }
}
// One button: approve THIS spec (its fingerprint) and start the build -- not two approvals on the same thing.
async function approveAndBuild() {
  const pr = S.proposal; if (!pr || !pr.ok) return;
  const m = $('propMsg'); if (m) m.textContent = t('propApproving');
  try {
    applyConversation(await api(specApprovalPath(), { method: 'POST',
      body: { brief_fingerprint: pr.brief_fingerprint, canon_ack: true, request_key: newKey(),
              windows: S.proposalWindows ? S.proposalWindows.read() : undefined } }));
    await requestBriefPlan(false);
    if (S.plan && S.plan.can_build) await startBuild();
    else if (m) m.textContent = (S.plan && S.plan.blocked_reason) ? S.plan.blocked_reason.message : t('readinessBlocked');
  } catch (e) { if (m) m.textContent = explain(e); }
}
function proposalCard() {
  const pr = S.proposal;
  if (!pr) return [];
  if (!pr.ok || !pr.cards) return [h('section', { class: 'proposal pending' }, h('p', {}, t('propNotYet')))];
  const price = proposalPrice(pr.price);
  S.proposalWindows = windowsChoice(pr.windows);
  const rowsOf = card => card.rows.map((r, i) => {
    const open = S.proposalOpen === r.key;
    const editor = open ? h('div', { class: 'rowEdit' },
      h('input', { type: 'text', id: 'propRowText', value: r.detail === '—' ? '' : r.detail, 'aria-label': r.title }),
      h('div', { class: 'row' },
        h('button', { type: 'button', onclick: () => proposalEdit('set_detail', r.key, $('propRowText').value) }, t('propSave')),
        h('button', { type: 'button', class: 'ghost', disabled: i === 0, onclick: () => proposalEdit('move_up', r.key) }, t('propUp')),
        h('button', { type: 'button', class: 'ghost', disabled: i === card.rows.length - 1, onclick: () => proposalEdit('move_down', r.key) }, t('propDown')),
        h('button', { type: 'button', class: 'ghost', onclick: () => proposalEdit('remove', r.key) }, t('propRemove')))) : null;
    return h('li', { class: `propRow${open ? ' open' : ''}`, 'data-key': r.key },
      h('button', { type: 'button', class: 'propRowBtn', 'aria-expanded': open ? 'true' : 'false',
                    onclick: () => { S.proposalOpen = open ? null : r.key; renderPlan(); } },
        h('span', { class: 'n' }, String(i + 1)), h('span', { class: 'title' }, r.title),
        h('span', { class: 'detail' }, r.detail), h('span', { class: 'edit' }, t('propEdit'))),
      editor);
  });
  return [h('section', { class: 'proposal', 'aria-labelledby': 'propTitle' },
    h('h2', { id: 'propTitle' }, t('propTitle')),
    ...pr.cards.map(card => h('div', { class: 'structureCard' },
      h('h3', {}, t('propLooks'), card.generic ? h('span', { class: 'pill warn' }, card.generic_reason || t('propGeneric')) : null),
      h('ol', { class: 'propRows' }, rowsOf(card)))),
    price ? h('div', { class: 'propPrice' }, h('span', {}, t('propPrice')), h('b', {}, price.amount),
      h('span', { class: 'pill warn' }, price.label), h('small', {}, price.basis)) : null,
    pr.facts && pr.facts.length ? h('div', {}, h('h3', {}, t('propFacts')),
      h('ul', { class: 'facts' }, pr.facts.map(f => h('li', {}, h('bdi', { dir: 'auto' }, f.source_ref))))) : null,
    h('div', { class: 'propLists' },
      h('div', {}, h('h3', {}, t('propIncluded')), h('ul', {}, pr.included.map(x => h('li', {}, x)))),
      h('div', {}, h('h3', {}, t('propExcluded')), h('ul', {}, pr.excluded.map(x => h('li', {}, x))))),
    S.proposalWindows.node,
    h('div', { class: 'row propActions' },
      h('button', { type: 'button', class: 'primary', id: 'approveAndBuildBtn',
                    disabled: Boolean(S.build && !isTerminal(S.build.status)) || Boolean(usedApproval() && usedApproval().brief_fingerprint === pr.brief_fingerprint), onclick: approveAndBuild },
        usedApproval() && usedApproval().brief_fingerprint === pr.brief_fingerprint ? t('approvalDone') : t('propApprove')),
      h('button', { type: 'button', class: 'secondary', onclick: beginBriefEdit }, t('propChange')),
      S.proposalUndo ? h('button', { type: 'button', class: 'ghost', onclick: proposalUndo }, t('propUndo')) : null),
    h('p', { class: 'msg', id: 'propMsg', role: 'alert' }))];
}
function renderPlan() {
  if (S.photoWaiting && (heroState[S.photoWaiting.id] || {}).choice) { S.photoWaiting = null; S.buildAdmissionError = ''; }      // answered, here or under the message
  const panel = $('planPanel'); const p = S.plan;
  renderProjectReadiness();
  if (!p) { panel.hidden = true; return; }
  panel.hidden = false;
  const facts = (label, items) => items && items.length ? [h('h3', {}, label), h('ul', { class: 'facts' }, items.map(x => h('li', {}, x)))] : [];
  const required = p.capabilities.filter(c => c.required);
  const lifecycle = required.filter(c => c.key.startsWith('software.'));
  const caps = [];
  if (lifecycle.length) caps.push(h('li', {}, h('span', {}, t('lifecycle')), h('span', { class: 'pill muted' }, t('byPipeline'))));
  for (const c of required.filter(c => !c.key.startsWith('software.'))) {
    // "I did not ask for this" (owner approval 2026-12-21): only a row the server marked can_dismiss; it shows its name in the
    // customer's words, never the planner's English purpose, and the button removes it from the plan for good (server-side).
    caps.push(h('li', { 'data-cap': c.key }, h('span', {}, c.can_dismiss && c.name ? c.name : (c.purpose || c.key)),
      h('span', { class: 'pill muted' }, c.executed_by === 'external provider' ? t('byProvider') : t('byPipeline')),
      c.can_dismiss ? h('button', { type: 'button', class: 'ghost dismissBtn', 'data-dismiss': c.key,
                                    onclick: () => dismissCapability(c.key, 'dismiss') }, t('dismissBtn')) : null));
  }
  const dismissedRows = (p.dismissed_capabilities || []).map(x => h('li', { 'data-dismissed': x.key }, h('span', {}, x.name || x.key),
    h('button', { type: 'button', class: 'ghost restoreBtn', 'data-restore': x.key, onclick: () => dismissCapability(x.key, 'restore') }, t('dismissRestore'))));
  // 2026-12-24: an infrastructure kind only the request's words asked for (scheduled jobs from "תזמון מכות") has the same button, and the
  // same removal on the server; the server marks the row (can_dismiss), nothing is decided here.
  const infra = p.infrastructure.map(i => h('li', { 'data-infra': i.kind }, h('span', {}, t(`k_${i.kind}`) || i.purpose), pill(i.readiness),
    i.can_dismiss ? h('button', { type: 'button', class: 'ghost dismissBtn', 'data-dismiss': i.kind,
                                  onclick: () => dismissCapability(i.kind, 'dismiss') }, t('dismissBtn')) : null));
  const sum = (p.brief_revision && S.disc && S.disc.summary) ? S.disc.summary : null;
  const briefKids = sum ? [
    h('h3', {}, t('sumGoal')), h('p', { class: 'summary' }, sum.goal),
    ...(sum.what_you_get ? [h('p', { class: 'summary what-you-get' }, sum.what_you_get)] : []),   // the website engine: one line of what they get (site_content/reading.py)
    ...Object.entries(sum.sections).filter(([, items]) => items.length).map(([g, items]) => [
      h('h3', {}, sum.group_titles[g]),
      h('ul', { class: 'answers' }, items.map(x => h('li', {}, h('span', { class: 'q' }, x.question), h('b', {}, x.value),
        h('span', { class: `pill ${x.source === 'answer' ? 'ok' : 'muted'}` }, t(`src_${x.source}`)))))]),
    ...facts(t('sumIncluded'), sum.included), ...facts(t('sumExcluded'), sum.excluded),
    ...(sum.semantic_review?.length ? [h('h3', {}, t('semanticTitle')),
      h('ul', { class: 'answers' }, sum.semantic_review.map(x => h('li', {},
        h('b', {}, x.label), h('span', { class: 'pill' },
        x.uncertain ? t('semanticUncertain') : x.included ? t('semanticIncluded') : t('semanticExcluded')),
        h('span', { class: 'meta' }, x.evidence))))] : []),
  ].flat() : [];
  const kids = [
    ...proposalCard(),
    h('h2', {}, t('planTitle')),
    h('section', { class: `readinessStatus ${readinessView(S.build, p).mode === 'built' ? 'built' : p.can_build ? 'ready' : 'blocked'}`,
                   role: 'status', 'aria-live': 'polite' },
      h('strong', {}, readinessView(S.build, p).mode === 'built' ? `${t('readinessBuilt')}. ${p.can_build ? t('readinessReady') : t('readinessNextBlocked')}`
                       : p.can_build ? t('readinessReady') : t('readinessBlocked')),
      !p.can_build && p.blocked_reason ? h('p', { class: 'blockedReason' }, p.blocked_reason.message) : null,
      !p.can_build ? h('p', {}, p.blocked_reason ? p.blocked_reason.next : t('readinessBlockedHelp')(requestEditLabel(p))) : null),
    ...briefKids,
    ...(mediaLines(p).length ? [h('h3', {}, t('mediaTitle')), h('ul', { class: 'facts media' }, mediaLines(p).map(x => h('li', {}, x)))] : []),
    h('h3', {}, t('understood')),
    h('p', { class: 'summary' }, p.product.summary || p.product.title),
    ...facts(t('roles'), p.product.user_roles), ...facts(t('data'), p.product.data_requirements),
    ...facts(t('integrations'), p.product.required_integrations),
    h('h3', {}, t('capabilities')), h('ul', { class: 'checklist' }, caps),
    ...(dismissedRows.length ? [h('h3', {}, t('dismissedTitle')), h('ul', { class: 'checklist dismissedList' }, dismissedRows)] : []),
    h('p', { class: 'msg', id: 'dismissMsg', role: 'alert' }),
    h('h3', {}, t('infrastructure')), h('ul', { class: 'checklist' }, infra),
    h('h3', {}, t('cost')),
    h('div', { class: 'cost' },
      h('div', {}, h('span', {}, t('creditsRequired')), h('b', {}, p.credits_required ?? t('costUnknown'))),
      h('div', {}, h('span', {}, t('creditsRemaining')),
        h('b', {}, (p.allowance && p.allowance.credits_remaining != null) ? p.allowance.credits_remaining : '—')),
      h('div', {}, h('span', {}, t('quoteStatus')), pill(p.build_authorization || 'UNKNOWN'))),
  ];
  if (p.prototype_qa_budget) {
    const qa = p.prototype_qa_budget;
    kids.push(h('section', { class: 'prototype-budget', 'aria-label': t('qaBudgetTitle') },
      h('h3', {}, t('qaBudgetTitle')),
      h('div', { class: 'cost' },
        h('div', {}, h('span', {}, t('qaBudgetRemaining')), h('b', {}, money(qa.remaining_usd))),
        h('div', {}, h('span', {}, t('qaBudgetLimit')), h('b', {}, money(qa.per_build_max_usd)))),
      h('p', { class: 'meta' }, t('qaBudgetActual'))));
  }
  if (p.clarification_questions.length) {
    kids.push(h('h3', {}, t('questions')), h('ul', { class: 'checklist' }, p.clarification_questions.map(q => h('li', {}, q.question))));
  }
  if (p.blockers.length) {
    const missingCapabilityNames = {
      'ai.agent.tools': ['סוכן AI המבצע פעולות', 'Agent tool execution', 'وكيل ذكاء اصطناعي ينفّذ إجراءات'],
      'integration.maps': ['מפות אינטראקטיביות', 'Interactive maps', 'خرائط تفاعلية'],
      'media.audio.tts': ['יצירת קול וקריינות', 'Text-to-speech', 'تحويل النص إلى صوت وتعليق صوتي'],
      'outbound': ['שליחת מיילים או התראות', 'Outgoing emails or notifications', 'إرسال رسائل بريد إلكتروني أو إشعارات'],
      'target.agent': ['מוצר מסוג סוכן AI', 'AI agent product', 'منتج من نوع وكيل ذكاء اصطناعي'],
    };
    const nameForMissing = g => {
      const names = missingCapabilityNames[g.key];
      return names ? names[{ he: 0, en: 1, ar: 2 }[S.lang] ?? 1] : String(g.purpose || g.key || t('unknownBlocker'));
    };
    const title = b => blockerTitle(b, p);
    const titles = [...new Set(p.blockers.map(title))];
    // Never imply that editing the request is the only remedy for a missing
    // provider quote. A configured-but-unpriced capability needs operator
    // pricing or an explicit, user-approved scope change.
    // 2026-12-20: with a cost_quote_unknown blocker its own title says the same sentence, so adding quoteUnverified showed two
    // near-identical red lines (the owner's phone). The line is added only when no title already says it.
    if (p.blockers.some(b => b.code === 'cost_quote_unknown' || b.code === 'cost_quote_unavailable')
        && !titles.includes(t('b_cost_quote_unknown'))) {
      titles.push(t('quoteUnverified'));
    }
    kids.push(h('h3', {}, t('blockersTitle')), h('ul', { class: 'blockers' }, titles.map(x => h('li', {}, x))),
      ...(Array.isArray(p.unavailable_requirements) && p.unavailable_requirements.length ? [
        h('h4', {}, t('quoteMissingTitle')),
        h('ul', { class: 'quoteMissing' }, p.unavailable_requirements.map(g => h('li', {}, nameForMissing(g)))),
        h('p', { class: 'hint' }, t('quoteMissingHelp')(requestEditLabel(p)))
      ] : []),
      // 409 spec_not_approved / plan_not_verified: the same approval button as in the conversation, right here
      ...(p.brief_fingerprint && p.blockers.some(b => ['spec_not_approved', 'plan_not_verified', 'brief_stale'].includes(b.code)) ? [
        h('button', { type: 'button', class: 'primary', onclick: async () => {
          if (await sendChat({ brief_fingerprint: p.brief_fingerprint }, t('actApproveSpec'), specApprovalPath)) {
            S.plan = null; await requestBriefPlan();
          }
        } }, t('actApproveSpec'))] : []));
  }
  const approved = Boolean(usedApproval() && usedApproval().build_contract_id === p.build_contract_id);          // the server answers a second start of this plan with the same build
  kids.push(h('div', { class: 'row' },
    h('button', { id: 'confirmBtn', disabled: !p.can_build || approved || Boolean(S.build && !isTerminal(S.build.status)), onclick: startBuild },
      approved ? t('approvalDone') : p.brief_revision ? t('approveBuild') : t('confirm')),
    h('button', { class: 'secondary', onclick: () => {
      if (S.disc) { beginBriefEdit(); }
      else $('chatInput').focus(); } }, requestEditLabel(p))));
  kids.push(h('p',{id:'planMsg',class:'msg',role:'alert'},S.buildAdmissionError||''));
  if (S.rightsWaiting && S.rightsWaiting.project === pid() && !S.rightsWaiting.change) kids.push(rightsCard(S.rightsWaiting, () => renderPlan(), () => startBuild()));
  if (S.photoWaiting && S.photoWaiting.project === pid()) { const q = photoWaitingCard(S.photoWaiting.id); if (q) kids.push(q); }
  panel.replaceChildren(...kids);
}

/* ---------- build ---------- */
const isTerminal = s => ['ready', 'failed', 'cancelled', 'READY', 'FAILED', 'CANCELLED'].includes(s);
let buildStarting = false;
async function startBuild() {
  if (!S.plan || !S.plan.can_build || buildStarting) return;
  const buildProjectId = pid();
  const plan = S.plan;
  const prompt = (S.disc && S.disc.prompt) || 'build';
  const idempotencyStorageKey = `148ai_build_idempotency:${buildProjectId}:${plan.build_contract_id}`;
  // One click = one request; the server also returns the existing build for
  // an already-approved plan instead of starting a second one.
  buildStarting = true;
  S.buildAdmissionError=''; S.photoWaiting = null; S.rightsWaiting = null; for (const st of Object.values(heroState)) st.stopped = null;      // what was said about the build before is not about this one
  // Show approval progress immediately, without inventing a build ID or task.
  $('progressPanel').hidden = false;
  resetBuildPanel(); renderLog();
  $('buildMsg').textContent = t('checkingApproval');
  openTab('build');
  try {
    let idempotencyKey = localStorage.getItem(idempotencyStorageKey);
    if (!idempotencyKey) {
      idempotencyKey = newKey();
      localStorage.setItem(idempotencyStorageKey, idempotencyKey);
    }
    // Directive 2026-10-09 §5: the server binds this approval to the user,
    // the brief revision, the plan and the price; the build consumes it once.
    let approvalId = null;
    if (plan.brief_revision) {
      const a = await api(`/api/v28/projects/${buildProjectId}/approvals`, { method: 'POST',
        body: { build_contract_id: plan.build_contract_id, brief_revision: plan.brief_revision } });
      approvalId = a.approval_id;
    }
    const d = await api(`/api/v28/projects/${buildProjectId}/builds`, { method: 'POST',
      body: { prompt, build_contract_id: plan.build_contract_id,
              approval_id: approvalId, idempotency_key: idempotencyKey,
              ...(S.resumeFromBuildId && S.resumeForProjectId === buildProjectId
                ? { resume_from_build_id: S.resumeFromBuildId } : {}) } });
    localStorage.removeItem(idempotencyStorageKey);
    S.resumeFromBuildId = null;
    S.resumeForProjectId = null;
    if (pid() !== buildProjectId) return;
    S.build = { id: d.build_id, status: d.status || 'queued', phase: d.duplicate ? '' : 'QUEUED', evidence: {} };
    if (plan.brief_revision) S.usedApproval = { build_id: d.build_id, brief_revision: plan.brief_revision, brief_fingerprint: plan.brief_fingerprint, build_contract_id: plan.build_contract_id };
    renderChat();
    renderPlan(); renderTrack(); renderBuilt(); openTab('build'); pollBuild();
    if (d.duplicate) $('buildMsg').textContent = t('duplicateBuild');
  } catch (e) {
    if (e.status >= 400 && e.status < 500) {
      localStorage.removeItem(idempotencyStorageKey);
    }
    if (e.detail && e.detail.error === 'resume_checkpoint_unavailable') {
      S.resumeFromBuildId = null;
      S.resumeForProjectId = null;
    }
    if (pid() !== buildProjectId) return;
    const photo = e.detail && e.detail.error === 'photo_consent_needed';      // the question is shown beside the approval also when an earlier build is on the screen
    const rights = e.detail && e.detail.error === 'rights_question';      // the one question about rights (omni_prod/rights_meaning.py), before anything is paid for
    if (rights) S.rightsWaiting = { project: buildProjectId, card: e.detail.rights, picked: {}, error: '' };
    const waiting = photo || rights;
    if(!S.build||waiting){
      S.buildAdmissionError=explain(e);
      S.photoWaiting = photo ? { project: buildProjectId, id: e.detail.attachment_id } : null;
      if (S.photoWaiting) delete heroState[S.photoWaiting.id];      // what the server says now, not what this page remembers
      if(e.status===409)await requestBriefPlan(false);
      if(!S.build)$('progressPanel').hidden = true; else $('buildMsg').textContent=explain(e);
      renderPlan();renderTrack();openTab('plan');
    }else $('buildMsg').textContent=explain(e);
  } finally {
    buildStarting = false;
  }
}
async function pollBuild() {
  // One poll loop at a time (2026-10-30): a second call used to arm a second timer, so the loops stacked.
  clearTimeout(S.timers.build);
  if (!S.build) return;
  const project = S.projectId, buildId = S.build.id;
  try {
    const d = await api(`/api/v28/projects/${pid()}/builds/${encodeURIComponent(S.build.id)}`);
    if (!stillOn(project) || !S.build || S.build.id !== buildId) return;
    S.build = { ...S.build, ...d };
    await pollEvents();
    await loadTasks();
    renderTrack(); renderEvidence(); renderTasks(); renderChat();
    if (isTerminal(d.status)) {
      refreshWorkspaceBalance();
      renderPlan();
      if (String(d.status).toLowerCase() === 'ready' && d.result_version_id) {
        S.newBuildOpen = false;
        await loadVersions();
        startPreview(d.result_version_id);
      } else if (d.result_version_id) { await loadVersions(); }
      else renderBuilt();
      return;
    }
  } catch (e) { $('buildMsg').textContent = explain(e); }
  clearTimeout(S.timers.build);
  S.timers.build = setTimeout(pollBuild, 2500);
}
/* Directive 2026-10-09 §10/§12: live log + stop. */
async function pollEvents() {
  const b = S.build; if (!b || !b.id) return;
  if (b.logFor !== b.id) { b.logFor = b.id; b.log = []; b.logAfter = 0; }
  const project = S.projectId;
  try {
    const d = await api(`/api/v28/projects/${pid()}/builds/${encodeURIComponent(b.id)}/events?after=${b.logAfter || 0}`);
    if (!stillOn(project) || S.build !== b) return;
    for (const e of d.events || []) { b.log.push(e); b.logAfter = Math.max(b.logAfter || 0, e.seq); }
  } catch (e) { /* the log is a convenience; status polling carries on */ }
}
// Lines the server writes to the build log in Hebrew that this screen has in every language (S4.2: the janitor's
// recovery lines, omni_prod/maintenance.py RECOVERY_LINES): shown in the customer's language, any other line as written.
const SERVER_LOG_LINES = ['logResumed', 'logRestarted'];
SERVER_LOG_LINES.push('logGameReturn');      // a free game's return after it passed every check (omni_prod/build_control.py GAME_RETURN_LINES)
function serverLine(message) {
  const key = SERVER_LOG_LINES.find(k => T.he[k] === message);
  return key ? t(key) : message;
}
function renderLog() {
  const b = S.build; const box = $('liveLog'); const list = $('liveLogList');
  if (!b) {                    // an explicit empty state, never the lines of a build of another project
    box.hidden = $('progressPanel').hidden;
    list.replaceChildren(h('li', { class: 'ev muted' }, t('logNoBuild')));
    return;
  }
  box.hidden = false;
  const fmt = iso => { try { return new Date(iso).toLocaleTimeString(locale(), { hour: '2-digit', minute: '2-digit', second: '2-digit' }); } catch (e) { return ''; } };
  const rows = (b.log || []).slice(-60).map(e => h('li', { class: `ev ${e.kind}` }, h('time', {}, fmt(e.at)), ' ', serverLine(e.message)));
  const atEnd = list.scrollHeight - list.scrollTop - list.clientHeight < 24;
  list.replaceChildren(...(rows.length ? rows : [h('li', { class: 'ev muted' }, t('logEmpty'))]));
  if (atEnd) list.scrollTop = list.scrollHeight;  // follow the newest line unless the user scrolled up
}
function renderControls() {
  const b = S.build; const row = $('buildControls'); const btn = $('cancelBuildBtn');
  const live = b && !isTerminal(b.status);
  row.hidden = !live;
  if (!live) return;
  btn.disabled = Boolean(b.cancelRequested);
  $('cancelHint').textContent = b.cancelRequested ? t('stopping') : '';
}
async function cancelBuild() {
  const b = S.build; if (!b || isTerminal(b.status) || b.cancelRequested) return;
  if (!window.confirm(t('stopConfirm'))) return;
  b.cancelRequested = true; renderControls();
  try {
    const d = await api(`/api/v28/projects/${pid()}/builds/${encodeURIComponent(b.id)}/cancel`, { method: 'POST' });
    if (d.outcome === 'cancelled') { clearTimeout(S.timers.build); pollBuild(); }
  } catch (e) { b.cancelRequested = false; renderControls(); $('buildMsg').textContent = explain(e); }
}
const PHASE_ORDER = ['PLANNING', 'INFRASTRUCTURE', 'ASSETS', 'GENERATING', 'VERIFYING'];
// The owner's chat, 2026-12-20: the status line read "הבנייה רצה · GENERATING", the server's stage name shown to a customer. A phase is
// said by the name of its step on the build track, in the customer's language; a phase this list does not know is logged and left out,
// never shown raw.
const PHASE_STEP = { QUEUED: 'phaseQueued', RECOVERING: 'phaseRecovering', PLANNING: 'stepPlanning', INFRASTRUCTURE: 'stepInfra', ASSETS: 'stepAssets',
  GENERATING: 'stepGenerate', VERIFYING: 'stepGates', CANCELLED: 'phaseCancelled' };
function phaseLabel(phase) {
  if (!phase) return '';
  const key = PHASE_STEP[String(phase).toUpperCase()];
  if (!key) { console.error('unknown build phase, not shown:', phase); return ''; }
  return t(key);
}
function renderTrack() {
  if (S.build?.status) rememberBuildState(S.build.status);
  if (S.build && buildCardKey() !== S.buildCardKey) renderChat();     // warehouse 124: the build card follows the build
  renderProjectReadiness();
  const panel = $('progressPanel');
  if (!S.build) { panel.hidden = true; return; }
  panel.hidden = false;
  const b = S.build; const ev = (b && b.evidence) || {};
  const status = b ? String(b.status).toLowerCase() : null;
  const phase = b ? String(b.phase || '').toUpperCase() : null;
  const reached = PHASE_ORDER.indexOf(phase);
  const failedCode = status === 'failed' ? (b.error_code || '') : '';
  // Step at which a failed build stopped. Steps after it never ran: they are
  // shown as skipped, never as done (a failed build once showed the quality
  // gates as passed although generation had failed before them).
  const FAIL_STEP = { infrastructure_not_configured: 1, capability_not_configured: 2, capability_gate_failed: 2, image_mismatch: 2,
    worker_exception: 3, build_timeout: 3, provider_liability_unknown: 3, worker_lost: 3, checkpoint_unusable: 3, preview_not_ready: 3, model_budget_exhausted: 3, model_unavailable: 3, model_bad_output: 3, model_output_exhausted: 3, model_game_rejected: 3, attempt_ledger_unavailable: 3, plan_violation: 3, provider_quota_exhausted: 3, model_policy_blocked: 3, verification_failed: 3, release_policy_failed: 4, release_policy_unavailable: 4, quality_gate_failed: 4, security_gate_failed: 4, rights_gate_not_clear: 4 };
  const failedIdx = failedCode in FAIL_STEP ? FAIL_STEP[failedCode] : -1;
  const preview = S.preview;
  const steps = [];
  // the owner's example (screen 07): each step is a card whose state is written, not colour alone
  const push = (name, state, note) => steps.push(h('li', { class: `step ${state}` }, h('span', { class: 'dot', 'aria-hidden': 'true' }),
    h('div', {}, h('span', { class: 'name' }, name), h('span', { class: 'pill stepTag' }, t('stepState')[state] || state),
      note ? h('span', { class: 'note' }, note) : null)));
  // A build exists only for an approved plan (after a reload the plan itself is not reloaded).
  push(t('stepPlanning'), (S.plan || b) ? 'done' : 'active');
  push(t('stepContract'), S.plan ? (S.plan.status === 'READY' ? 'done' : 'failed') : b ? 'done' : 'pending',
    S.plan && S.plan.status !== 'READY' ? t('err409') : null);
  const backendStep = (key, idx, failCodes, note) => {
    if (!b) return push(t(key), 'pending', note);
    if (failCodes.includes(failedCode)) return push(t(key), 'failed', friendlyError(b));
    if (status === 'ready') return push(t(key), 'done', note);
    if (status === 'failed') return push(t(key), (failedIdx >= 0 ? idx < failedIdx : reached > idx) ? 'done' : 'skipped', note);
    if (status === 'queued') return push(t(key), 'pending', idx === 0 ? queuedNote(b) : note);
    if (status === 'cancelled') return push(t(key), 'skipped', null);
    return push(t(key), reached === idx ? 'active' : reached > idx ? 'done' : 'pending', note);
  };
  const infraEv = ev.infrastructure; const capEv = ev.capabilities;
  backendStep('stepInfra', 1, ['infrastructure_not_configured'], infraEv === null && status === 'ready' ? t('none') : null);
  backendStep('stepAssets', 2, ['capability_not_configured', 'capability_gate_failed', 'image_mismatch'], null);
  const repairNote = b && b.repair_rounds !== undefined && b.repair_rounds !== null && isTerminal(b.status) ? t('repairs')(b.repair_rounds) : t('noteGenerate');
  backendStep('stepGenerate', 3, ['worker_exception', 'checkpoint_unusable', 'preview_not_ready', 'model_budget_exhausted', 'model_unavailable', 'model_bad_output', 'model_game_rejected', 'model_output_exhausted', 'attempt_ledger_unavailable', 'plan_violation', 'provider_quota_exhausted', 'model_policy_blocked', 'verification_failed'], repairNote);
  backendStep('stepGates', 4, ['quality_gate_failed', 'security_gate_failed', 'rights_gate_not_clear'], null);
  let pState = (!preview && (status === 'cancelled' || status === 'failed')) ? 'skipped' : 'pending', pNote = null;
  if (preview) {
    const ps = preview.status;
    if (ps === 'RUNNING') pState = 'done';
    else if (['FAILED', 'NOT_PREVIEWABLE', 'UNAVAILABLE'].includes(ps)) { pState = 'failed'; pNote = preview.error_message; }
    else if (ps === 'EXPIRED' || ps === 'STOPPED') { pState = 'skipped'; pNote = t('previewExpired'); }
    else pState = 'active';
  }
  push(t('stepPreview'), pState, pNote);
  $('track').replaceChildren(...steps);
  if (status === 'failed' && !S.preview) renderPreview();
  renderControls(); renderLog();
  const msg = $('buildMsg'); msg.className = 'msg';
  if (status === 'ready') { msg.className = 'msg ok'; msg.textContent = t('buildReady'); const nr = notRunLine(b); if (nr) msg.append(h('div', { class: 'notrun' }, nr));
    for (const line of leftOutImageLines(b.evidence)) msg.append(h('div', { class: 'notrun', 'data-left-out': '1' }, line));
    for (const line of pictureCountLines(b.evidence)) msg.append(h('div', { class: 'notrun', 'data-pictures-count': '1' }, line));
    for (const line of gameLines(b.evidence)) msg.append(h('div', { class: 'notrun', 'data-game-line': '1', dir: 'auto' }, line));
    for (const line of rightsLines(b.evidence)) msg.append(h('div', { class: 'notrun', 'data-rights-line': '1', dir: 'auto' }, line));
    for (const line of judgeLines(b.evidence)) msg.append(h('div', { class: 'notrun', 'data-judge-line': '1', dir: 'auto' }, line));
    const iconLine = iconFromLogoLine(b.evidence); if (iconLine) msg.append(h('div', { class: 'notrun', 'data-icon-from-logo': '1' }, iconLine)); }
  else if (status === 'cancelled') { msg.replaceChildren(...cancelledView(b)); }
  else if (status === 'failed') {
    // Plain words (owner 2026-11-21): what happened, what happened to the money, and the one action -- as a button.
    const fv = failureView(b);
    msg.replaceChildren(fv.text);
    msg.append(h('div', {}, failureButton(fv)));
    // The checks that did not run (warehouse 104), why the repair stopped (warehouse 102) and the raw message: owner only.
    const tech = ownerTech(b);
    if (tech) msg.append(h('details', { class: 'tech' }, h('summary', {}, t('ownerTech')),
      ...tech.lines.map(x => h('div', { class: 'notrun' }, x)), h('code', { dir: 'ltr' }, tech.raw)));
    // CEO 2026-11-08: a failed founder build keeps its best candidate as a draft version; open it next to the failures.
    if (b.result_version_id) {
      const btn = h('button', { class: 'btn', type: 'button' }, t('openDraftPreview'));
      btn.addEventListener('click', () => startPreview(b.result_version_id));
      msg.append(h('div', {}, btn));
    }
  }
  else msg.textContent = '';
}

/* ---------- preview ---------- */
async function startPreview(versionId) {
  S.preview = { status: 'STARTING', version_id: versionId }; renderPreview(); renderTrack();
  try {
    const d = await api(`/api/v28/projects/${pid()}/versions/${encodeURIComponent(versionId)}/previews`, { method: 'POST' });
    S.previewId = d.preview_id; pollPreview();
  } catch (e) {
    const notPreviewable = e.status === 422;
    S.preview = { status: notPreviewable ? 'NOT_PREVIEWABLE' : 'UNAVAILABLE', version_id: versionId,
      error_message: notPreviewable ? (e.detail && e.detail.reason) || e.message : explain(e) };
    renderPreview(); renderTrack();
  }
}
async function pollPreview() {
  if (!S.previewId) return;
  try {
    const d = await api(`/api/v28/projects/${pid()}/previews/${encodeURIComponent(S.previewId)}`);
    S.preview = d; renderPreview(); renderTrack();
    if (['RUNNING', 'FAILED', 'NOT_PREVIEWABLE', 'EXPIRED', 'STOPPED'].includes(d.status)) return;
  } catch (e) { S.preview = { status: 'UNAVAILABLE', error_message: explain(e) }; renderPreview(); return; }
  S.timers.preview = setTimeout(pollPreview, 2000);
}
function renderPreview() {
  if (S.build && buildCardKey() !== S.buildCardKey) renderChat();     // warehouse 124: the build card follows the preview
  const p = S.preview; const frame = $('previewFrame'); const empty = $('previewEmpty'); const text = $('previewEmptyText');
  const link = $('openPreviewLink'); const refresh = $('refreshPreviewBtn');
  const running = p && p.status === 'RUNNING' && p.preview_url;
  frame.hidden = !running; empty.hidden = Boolean(running);
  refresh.disabled = !running; link.setAttribute('aria-disabled', running ? 'false' : 'true');
  $('previewUrl').textContent = running ? p.preview_url : '—';
  const note = $('previewDataNote');
  note.hidden = !running;
  if (running) note.textContent = p.data_storage === 'persistent' ? t('dataPersistent') : t('dataTemporary');
  renderSharing(running ? p : null);
  if (running) {
    // Autonomous completion §4: previews are private; open them with the
    // owner's short-lived access link (the router turns it into a cookie).
    const acc = S.previewAccess && S.previewAccess.id === p.id ? S.previewAccess : null;
    if (!acc) { requestPreviewAccess(p); return; }
    if (frame.dataset.access !== acc.url) { frame.dataset.access = acc.url; frame.src = acc.url; }
    link.href = acc.url;
    if (window.VE) VE.onPreview();
    return;
  }
  delete frame.dataset.access;
  link.removeAttribute('href');
  if (frame.src) frame.removeAttribute('src');
  let message = t('noPreview');
  if (p) {
    if (p.status === 'NOT_PREVIEWABLE') message = t('previewNotPreviewable') + (p.error_message || '');
    else if (p.status === 'UNAVAILABLE') message = t('previewUnavailable') + (p.error_message || '');
    else if (p.status === 'FAILED') message = t('previewFailed') + (p.error_message || '');
    else if (p.status === 'EXPIRED' || p.status === 'STOPPED') message = t('previewExpired');
    else message = t('previewStarting');
  }
  text.textContent = message;
  // A project opened later (or a preview that was unavailable) can start one
  // for its current version too, not only right after a build or a change.
  const canRetry = currentVersionId() && (!p || ['EXPIRED', 'STOPPED', 'FAILED', 'UNAVAILABLE'].includes(p.status));
  empty.querySelector('.previewRecovery')?.remove();
  const buildFailed = S.build?.status?.toLowerCase() === 'failed' && !p;
  empty.classList.toggle('previewFailed', buildFailed);
  if (buildFailed) {
    const recovery = failureView(S.build);
    text.textContent = recovery.text;
    const recover = failureButton(recovery);
    recover.addEventListener('click', () => window.VE?.setPane('chat'), {capture:true});
    empty.append(h('div', { class: 'previewRecovery' }, recover));
  }
  const existing = empty.querySelector(':scope > button'); if (existing) existing.remove();
  // review F1 (2026-11-22): a failed rebuild does not hide the preview of the version that already works
  if (canRetry) empty.append(h('button', { class: 'secondary', onclick: () => startPreview(currentVersionId()) }, t('startPreview')));
  if (window.VE) VE.onPreview();
}

let accessPending = null;
async function requestPreviewAccess(p) {
  if (accessPending === p.id) return;
  accessPending = p.id;
  try {
    const d = await api(`/api/v28/projects/${pid()}/previews/${encodeURIComponent(p.id)}/access`, { method: 'POST' });
    S.previewAccess = { id: p.id, url: d.url };
  } catch (e) {
    S.previewAccess = null; $('previewEmptyText').textContent = explain(e);
  } finally { accessPending = null; }
  renderPreview();
  if (buildCardKey() !== S.buildCardKey) renderChat();     // warehouse 124: the build card shows the preview that is running
}
function renderSharing(p) {
  const box = $('previewSharing'); if (!box) return;
  box.hidden = !p;
  if (!p) return;
  const mode = p.access_mode || 'PRIVATE';
  const sel = h('select', { 'aria-label': t('shareLabel'), onchange: async (ev) => {
    try {
      const d = await api(`/api/v28/projects/${pid()}/previews/${encodeURIComponent(p.id)}/sharing`, { method: 'POST', body: { mode: ev.target.value } });
      S.preview = { ...S.preview, access_mode: d.access_mode }; S.shareUrl = d.share_url || null; renderPreview();
    } catch (e) { $('previewDataNote').textContent = explain(e); }
  } }, ...['PRIVATE', 'SHARED', 'PUBLIC'].map(m => h('option', { value: m, selected: m === mode }, t('share' + m))));
  const kids = [h('span', {}, t('shareLabel') + ': '), sel];
  if (mode === 'SHARED' && S.shareUrl) kids.push(h('input', { readonly: true, value: S.shareUrl, dir: 'ltr', 'aria-label': t('shareLink'), onfocus: (e) => e.target.select() }));
  box.replaceChildren(...kids);
}
// warehouse 104 (owner, 2026-11-15): the checks that did not run are named, never hidden in a count or in "did not pass
// or did not run". The list is the quality report's own (release_policy.QualityReport.not_run); a failed build with no
// report stopped before any check.
// Review 2026-11-15: "no check ran" is said only for the failure codes the worker emits before any check (the engine
// died); a failed build whose report could not be generated, or a report stored before the list existed, says nothing
// rather than guessing.
function notRunLine(b) {
  const NO_REPORT_BEFORE_CHECKS = ['worker_exception', 'model_budget_exhausted', 'model_unavailable', 'model_bad_output', 'model_game_rejected', 'model_output_exhausted', 'provider_quota_exhausted', 'model_policy_blocked', 'attempt_ledger_unavailable', 'plan_violation'];
  const status = b ? String(b.status || '').toLowerCase() : '';
  if (status !== 'failed' && status !== 'ready') return '';
  const qr = b.evidence && b.evidence.quality_report;
  if (!qr) return status === 'failed' && NO_REPORT_BEFORE_CHECKS.includes(b.error_code) ? t('checksNoneRan') : '';
  if (!Array.isArray(qr.not_run)) return '';
  const names = t('checkNames') || {};
  const list = qr.not_run.map(c => names[c.check] || c.check);
  return list.length ? `${t('checksNotRun')}: ${list.join(', ')}.` : '';
}
// warehouse 102 (owner, 2026-11-15, narrow scope): why the automatic repair stopped, in the customer's words. The reason
// is the engine's own (autonomous_core stop_reason, stored by the worker as evidence.repair_stop_reason); a reason the
// table does not know is shown as it is, never hidden.
function stopReasonLine(b) {
  if (!b || String(b.status || '').toLowerCase() !== 'failed') return '';
  const reason = b.evidence && b.evidence.repair_stop_reason;
  if (!reason || reason === 'passed' || reason === 'no_repair_adopted') return '';
  const words = t('repairStops') || {};
  return words[reason] || `${t('repairStopped')}: ${reason}`;
}
function friendlyError(b) {
  const known = (t('errCodes') || {})[b.error_code];
  // #335 (d): which detail is missing, in the customer's words
  if (b.error_code === 'needs_customer_input') {
    const names = t('failMissing') || {};
    const m = String(b.error_message || '').match(/missing from the customer: ([a-z, ]+)/);
    // a detail the table has no words for is not named at all: its internal key is never shown
    const what = m ? m[1].split(',').map(x => names[x.trim()]).filter(Boolean).join(', ') : '';
    return known + (what ? ' (' + what + ')' : '');
  }
  if (b.error_code === 'image_mismatch') {
    // Michael 2026-11-15: judged in seconds -- what was asked, and what the vision model saw
    const m = String(b.error_message || '').match(/asked "([^"]*)"; the image shows "([^"]*)"/);
    if (m) return known + ({ en: ` Asked: "${m[1]}". The image shows: "${m[2]}".`,
                            ar: ` طلبتم: "${m[1]}". في الصورة: "${m[2]}".` }[S.lang] ?? ` ביקשתם: "${m[1]}". בתמונה: "${m[2]}".`);
    // The owner, 2026-11-23 (ShayFly, bld_7b541f93): the image was never checked -- "without the subject they were
    // made from" is NOT_RUN, not a mismatch. The customer must not read that the picture does not match when nobody
    // looked at it; say honestly it was not clear what the picture should show.
    if (/without the subject they were made from|could not be checked against the request/.test(String(b.error_message || '')))
      return (t('errCodes') || {}).image_not_described || known;
    return known;
  }
  // 2026-11-08: 'all model routes failed: ... does not fit the remaining budget' is the build budget running out,
  // not the providers being down (bld_e6b94762 showed 'providers unavailable' while every route was over budget).
  if (b.error_code === 'model_unavailable' && /does not fit the remaining budget/.test(String(b.error_message || '')))
    return (t('errCodes') || {}).model_budget_exhausted || known;
  // the page developer's own cost ceiling (site_content/page_developer.py DesignCeiling): money, not the request and not the content
  if (b.error_code === 'model_budget_exhausted' && /page developer reached its ceiling of \$/.test(String(b.error_message || '')))
    return (t('errCodes') || {}).page_design_budget || known;
  // ... and its call ceiling: the number of steps, not the size of the request
  if (b.error_code === 'model_budget_exhausted' && /page developer reached its ceiling of \d+ calls/.test(String(b.error_message || '')))
    return (t('errCodes') || {}).page_design_calls || known;
  // 78: the app started and served an empty page -- never "the site did not start".
  if (b.error_code === 'preview_not_ready' && /generated interface is empty/.test(String(b.error_message || ''))) {
    const m = String(b.error_message || '').match(/missing: ([a-z,]+)/);
    const names = t('uiMissing') || {};
    const parts = (m ? m[1].split(',') : []).map(k => names[k]).filter(Boolean);
    return t('uiEmpty') + (parts.length ? ': ' + t('uiMissingLead') + ' ' + parts.join(', ') : '') + ', ' + t('uiEmptyTail');
  }
  // No words for this code: one default line. The raw message and the code are the owner's (ownerTech), never the customer's.
  // Warehouse 70: and never silently -- the customer gets the default line, the console gets the code, so a failure that has
  // no words of its own is named in the console (once per code). The console is the customer's browser: nothing reaches us
  // from it yet (no client-error reporting), so this is a trace for whoever opens the console, not an alert.
  if (!known) noWordsFor('friendlyError', b.error_code);
  return known || t('failUnknown');
}
// Who sees the technical blocks: only the owner's account. /api/v28/me says is_founder (pricing.m5_founder_account);
// anything else -- false, missing, not loaded, not a boolean -- is a customer.
function ownerView() {
  return Boolean(S.me && S.me.is_founder === true);
}
// "You were not charged" is said only when the build's own record says the reservation was released (the worker's
// evidence.billing; maintenance.reap_build), or for the three codes whose code path releases it without writing
// evidence (maintenance.run_once worker_lost; worker_tasks._fail_build_not_found; investor_app._close_preview_build).
const NOT_CHARGED_BILLING = ['released', 'exposure_checked_release'];
const NOT_CHARGED_CODES = ['worker_lost', 'build_not_found', 'preview_no_build_queue'];
// The charge is not known yet (maintenance: the reservation is held for reconciliation): never "not charged", whatever else is recorded.
const CHARGE_UNKNOWN_CODES = ['provider_liability_unknown'];
// The one action. Trying the same request again cannot help for these; the request itself has to change.
const FAIL_ACTION = { site_request_not_read: 'edit', needs_customer_input: 'input', model_budget_exhausted: 'edit', unsupported_dependency: 'edit', rights_gate_not_clear: 'edit' };
function failureView(b) {
  const what = friendlyError(b);
  const billing = b.evidence && b.evidence.billing;
  const notCharged = !CHARGE_UNKNOWN_CODES.includes(b.error_code)
    && (NOT_CHARGED_BILLING.includes(billing) || (!billing && NOT_CHARGED_CODES.includes(b.error_code)));
  // the page developer's own ceiling (money or steps) is not the request's fault: try again, as the conversation says (build_announcement.py)
  const pageCeiling = b.error_code === 'model_budget_exhausted' && /page developer reached its ceiling of/.test(String(b.error_message || ''));
  const action = !pageCeiling && Object.prototype.hasOwnProperty.call(FAIL_ACTION, b.error_code) ? FAIL_ACTION[b.error_code] : 'retry';
  const label = action === 'retry' ? t('actRetryBuild') : t('editAll');
  const anew = action === 'retry' && b.evidence && b.evidence.game_written_anew === true ? t('failWrittenAnew') : '';      // game_free/kept_answer.py
  const text = [what, notCharged ? t('failNotCharged') : '', t('failNext')[action](label)].filter(Boolean).join(' ');
  const resumeFrom = action === 'retry' ? (b.resume_from_build_id || null) : null;
  const kept = resumeFrom && b.retry_keeps_pictures === true ? ' ' + t('failKeepsPictures') : '';      // build_checkpoint.keeps_pictures
  return { what, notCharged, action, label, text: (anew ? `${what} ${anew}${text.slice(what.length)}` : text) + kept, resumeFrom };
}
// Warehouse 70 (and the review of #574): a change request that failed (modification_requests) ends with the engine's gate
// name -- verification, quality, security, rights -- or a build code, or no_change_produced, and its message is the
// engine's own English ("quality score 61 below minimum 70 ..."). A change has its OWN words (modErrCodes): the build's
// say "the site was built and saved", which is false here -- the candidate is stored only when it is ready for review, and
// the site the customer has is untouched. The one next step is the one that exists on that screen (the change box).
const MOD_GATE_CODES = { verification: 'verification_failed', quality: 'quality_gate_failed', security: 'security_gate_failed', rights: 'rights_gate_not_clear' };
const MOD_WORDS_AS = { provider_quota_exhausted: 'model_unavailable', model_policy_blocked: 'worker_exception' };
const MOD_FAIL_ACTION = { model_budget_exhausted: 'edit', rights_gate_not_clear: 'edit', no_change_produced: 'edit' };
const LOGGED_NO_WORDS = new Set();
// A code with no words is said once per code (not on every render or poll), in the console, never silently. That is all it
// does: the console is the customer's own browser, so nothing reaches us from it (no client-error reporting exists yet).
function noWordsFor(where, code) {
  const key = where + ':' + String(code);
  if (LOGGED_NO_WORDS.has(key)) return;
  LOGGED_NO_WORDS.add(key);
  console.error(`${where}: no customer words for failure code ${JSON.stringify(code)}`);
}
function notChargedFor(code, evidence) {
  const billing = evidence && evidence.billing;
  return !CHARGE_UNKNOWN_CODES.includes(code) && (NOT_CHARGED_BILLING.includes(billing) || (!billing && NOT_CHARGED_CODES.includes(code)));
}
function modFailureView(m) {
  const own = Object.prototype.hasOwnProperty;
  const code = own.call(MOD_GATE_CODES, m.error_code) ? MOD_GATE_CODES[m.error_code] : m.error_code;
  const key = own.call(MOD_WORDS_AS, code) ? MOD_WORDS_AS[code] : code;
  const words = t('modErrCodes') || {};
  const known = own.call(words, key) ? words[key] : null;
  if (!known) noWordsFor('modFailureView', m.error_code);
  const action = own.call(MOD_FAIL_ACTION, code) ? MOD_FAIL_ACTION[code] : 'retry';
  const own_words = code === 'game_addition' && /^(?:Refused|Missing): /.test(m.error_message || '') ? m.error_message.slice(9) : '';   // an addition to a game says what was bought and what was missing
  const receipt = m.evidence && m.evidence.game_addition && m.evidence.game_addition.receipt;          // what an addition to a game bought before it ended
  const bought = Boolean(receipt && [...(receipt.items || []), ...(receipt.unanswered || [])].length);          // never "not charged, nothing saved" over a purchase, or over a request that may have been charged
  const text = [own_words || known || t('modFailUnknown'), !bought && notChargedFor(code, m.evidence) ? t('failNotCharged') : '', bought ? t('modStayedBought') : t('modStayed'),
    receipt ? receipt.text : '', m.evidence && m.evidence.game_addition && m.evidence.game_addition.again ? '' : t('modFailNext')[action](t('modifySend'))].filter(Boolean).join(' ');
  return { text, raw: [m.error_code, m.error_message].filter(Boolean).join(': ') };
}
// What the customer reads for a change that did not end in a candidate (renderMod and the visual editor share it). The
// classifier's reason (NEEDS_CLARIFICATION, CONFLICT) is a model's free text with no wording rule, so it is the owner's
// (raw), and the customer reads a fixed sentence. ERROR is the screen's own message (explain), never a status keyword.
function modOutcomeView(m) {
  if (m.status === 'FAILED' && m.error_code === 'game_question') return { text: String(m.error_message || '').replace(/^Question: /, ''), raw: '', question: true };
  if (m.status === 'FAILED') return modFailureView(m);
  if (m.status === 'NEEDS_CLARIFICATION' || m.status === 'CLARIFICATION_REQUIRED')
    return { text: t('modNeedsClarity')(t('modifySend')), raw: [m.status, m.classification_reason].filter(Boolean).join(': ') };
  const built = m.evidence && m.evidence.game_addition && m.evidence.game_addition.receipt;
  if (m.status === 'CONFLICT' && built)          // a finished addition that can no longer be taken: what was bought for it is said
    return { text: `${t('modConflict')(t('modifySend'))} ${built.text}`, raw: [m.status, m.classification_reason].filter(Boolean).join(': ') };
  if (m.status === 'CONFLICT') return { text: t('modConflict')(t('modifySend')), raw: [m.status, m.classification_reason].filter(Boolean).join(': ') };
  return { text: m.error_message || t('modFailUnknown'), raw: '' };
}
// "Try building again", wherever it is shown (the build screen, the preview, the chat): back to the approval, carrying the saved step
// when there is one. The build screen's button used to drop it, so the same words started the build from the beginning.
async function retryBuild(resumeFrom) {
  S.resumeFromBuildId = resumeFrom || null;
  S.resumeForProjectId = S.resumeFromBuildId ? pid() : null;
  if (!S.plan) await requestBriefPlan();
  openTab('plan'); const c = $('confirmBtn'); if (c) c.focus();
}
function retryBuildButton(resumeFrom) {
  return h('button', { class: 'btn primary', type: 'button', onclick: () => retryBuild(resumeFrom) }, t('actRetryBuild'));
}
// A build its owner stopped: what happened, and, when it had saved a step, the same button a failed build has.
function cancelledView(b) {
  return [t('buildCancelled'), ...(b.resume_from_build_id ? [h('div', {}, retryBuildButton(b.resume_from_build_id))] : [])];
}
function failureButton(fv) {
  const go = fv.action === 'retry'
    ? () => retryBuild(fv.resumeFrom)
    : () => { if (S.disc) beginBriefEdit(); else { const i = $('chatInput'); if (i) i.focus(); } };
  return h('button', { class: 'btn primary', type: 'button', onclick: go }, fv.label);
}
function ownerTech(b) {
  if (!ownerView() || !b) return null;
  const lines = [notRunLine(b), stopReasonLine(b)].filter(Boolean);
  return { lines, raw: [b.error_code, b.error_message].filter(Boolean).join(': ') };
}
function requestEditLabel(p) {
  return p && p.brief_revision ? t('updateRequest') : t('editRequest');
}

/* ---------- versions ---------- */
function currentVersionId() { return S.versions.length ? S.versions[0].id : null; }
async function loadVersions() {
  const project = S.projectId;
  try {
    const d = await api(`/api/v28/projects/${pid()}/history`);
    if (!stillOn(project)) return;
    S.versions = (d.versions || []).slice().sort((a, b) => String(b.created_at).localeCompare(String(a.created_at)));
  } catch { S.versions = []; }
  renderVersions(); renderMod(); renderBuilt(); renderPreview();
  $('downloadBtn').disabled = !currentVersionId();
}
/* Once a project has a product, lead with what it is and how to change it;
   a new build from scratch stays one click away. */
function renderBuilt() {
  const v = S.versions[0];
  const building = (!!S.plan && !S.build) || (!!S.build && !isTerminal(S.build.status));
  $('builtPanel').hidden = !v;
  $('newBuildRow').hidden = !v || S.newBuildOpen || building;
  renderDiscovery();
  if (!v) return;
  $('builtName').textContent = v.title || v.message || t('workspaceVersion');
  $('builtSummary').textContent = v.summary || '';
  $('builtFeatures').replaceChildren(...(v.features || []).map((f) => h('li', {}, f)));
  let when = v.created_at;
  try { when = new Intl.DateTimeFormat(locale(), { dateStyle: 'short', timeStyle: 'short' }).format(new Date(v.created_at)); } catch { /* keep raw */ }
  $('builtMeta').replaceChildren(when,
    v.file_count ? ` · ${v.file_count} ${t('files')}` : '');
}
function renderVersions() {
  const panel = $('versionsPanel');
  panel.hidden = !S.projectId || !S.me;
  const list = $('versionsList');
  if (!S.versions.length) { list.replaceChildren(h('li', { class: 'meta' }, t('noVersions'))); return; }
  const fmt = new Intl.DateTimeFormat(locale(), { dateStyle: 'short', timeStyle: 'short' });
  list.replaceChildren(...S.versions.map((v, i) => {
    let when = v.created_at; try { when = fmt.format(new Date(v.created_at)); } catch { /* keep raw */ }
    return h('li', {},
      h('div', { class:'versionLabel' }, h('strong', {}, v.title || v.message || t('workspaceVersion')), h('div', { class: 'meta' }, when),
        h('details', {}, h('summary', {}, t('tab_details')), h('code', { dir:'ltr' }, v.id))),
      i === 0 ? h('span', { class: 'pill ok' }, t('current')) : h('button', { class: 'ghost', onclick: () => restoreVersion(v.id) }, t('restore')));
  }));
}
const activeVersionRestores = new Set();
async function restoreVersion(versionId) {
  const project = S.projectId;
  const notice = $('versionNotice');
  if (activeVersionRestores.has(project)) return;
  activeVersionRestores.add(project);
  notice.textContent = '';
  try {
    await api(`/api/v28/projects/${pid()}/rollback`, { method: 'POST', body: { target_version_id: versionId, message: 'rollback from workspace' } });
    if (!stillOn(project)) return;
    clearTimeout(S.timers.preview);
    S.preview = null; S.previewId = null; S.previewAccess = null;
    await loadVersions();
    if (stillOn(project)) { notice.className = 'msg ok'; notice.textContent = t('restored'); }
  } catch (e) {
    if (stillOn(project)) { notice.className = 'msg'; notice.textContent = explain(e); }
  } finally {
    activeVersionRestores.delete(project);
  }
}

/* ---------- modification ---------- */
async function sendModification(extra) {
  const followup = $('followup').value.trim(); const vid = currentVersionId();
  if (followup.length < 3 || !vid || modActive()) return null;
  $('modifyBtn').disabled = true;
  try {
    const d = await api(`/api/v28/projects/${pid()}/versions/${encodeURIComponent(vid)}/modifications`,
      { method: 'POST', body: { followup, ...(extra || {}) } });
    S.mod = { id: d.modification_id, status: 'QUEUED', source_version_id: vid, visual_edit: d.visual_edit || null };
    renderMod(); pollMod();
    return d;
  } catch (e) {
    if (e.status === 409 && e.detail && e.detail.error === 'target_ambiguous') throw e;   // the editor asks which element
    if (e.detail && e.detail.error === 'rights_question') {
      S.rightsWaiting = { project: S.projectId, change: true, extra: extra || null, card: e.detail.rights, picked: {}, error: '' };
      S.mod = { status: 'RIGHTS' }; renderMod(); return null;
    }
    S.mod = { status: 'ERROR', error_message: explain(e) }; renderMod(); return null;
  }
  finally { renderMod(); }
}
const MOD_DONE = ['READY_FOR_REVIEW', 'FAILED', 'ACCEPTED', 'REJECTED', 'SUPERSEDED', 'CLARIFICATION_REQUIRED', 'NEEDS_CLARIFICATION', 'CONFLICT', 'ERROR', 'CANCELLED'];
// One change at a time: the send button stays locked while a change is being
// built or waits for review (a double click once created two candidates).
// 2026-11-15: a queued build says how many jobs are ahead of it (the server's count; no number -> the plain line)
function queuedNote(b) {
  const n = b && b.queue_ahead;
  if (typeof n !== 'number' || !Number.isInteger(n) || n < 0) return t('queued');
  return n === 0 ? t('queuedNext') : t('queuedAhead')(n);
}
function modActive() { return !!(S.mod && S.mod.id && ['QUEUED', 'RUNNING', 'READY_FOR_REVIEW'].includes(S.mod.status)); }
async function pollMod() {
  if (!S.mod || !S.mod.id) return;
  try {
    const d = await api(`/api/v28/projects/${pid()}/modifications/${encodeURIComponent(S.mod.id)}`);
    S.mod = { ...S.mod, ...d, misses: 0 };
    try {  // live log of the change (autonomous completion §5)
      const ev = await api(`/api/v28/projects/${pid()}/modifications/${encodeURIComponent(S.mod.id)}/events?after=${S.mod.logAfter || 0}`);
      S.mod.log = (S.mod.log || []).concat(ev.events || []);
      if ((ev.events || []).length) S.mod.logAfter = ev.events[ev.events.length - 1].seq;
    } catch (e) { /* the log is a convenience */ }
    renderMod();
    if (MOD_DONE.includes(d.status)) return;
  } catch (e) {
    // A dropped or slow request is retried; only a real refusal ends polling.
    S.mod.misses = (S.mod.misses || 0) + 1;
    if (e.status && e.status !== 0 || S.mod.misses > 20) { S.mod = { ...S.mod, status: 'ERROR', error_message: explain(e) }; renderMod(); return; }
  }
  S.timers.mod = setTimeout(pollMod, 3000);
}
/* After a reload or project switch, pick up the latest change of this
   version: still running -> keep polling; ready -> show accept / reject. */
async function restoreMod() {
  const vid = currentVersionId();
  if (!vid) return;
  try {
    const d = await api(`/api/v28/projects/${pid()}/modifications/latest`);
    if (!d || !d.modification_id || d.source_version_id !== vid && !(d.status === 'CONFLICT' && d.addition_ended)) return;
    if (!['QUEUED', 'RUNNING', 'READY_FOR_REVIEW'].includes(d.status) && d.error_code !== 'game_question' && !d.addition_ended) return;
    // a version that waits shows its buttons only once its status is read: accepting a plan buys, so its estimate comes first
    S.mod = { id: d.modification_id, ...d, ...(d.status === 'READY_FOR_REVIEW' ? { status: 'RUNNING' } : {}) }; renderMod();
    pollMod();   // also for a candidate that waits and for an addition that ended: what it is (plan, estimate, what was bought) is in its status
  } catch { /* the panel simply starts empty */ }
}
async function cancelMod() {
  if (!S.mod || !S.mod.id || !window.confirm(t('stopChangeConfirm'))) return;
  S.mod.cancelRequested = true; renderMod();
  try {
    await api(`/api/v28/projects/${pid()}/modifications/${encodeURIComponent(S.mod.id)}/cancel`, { method: 'POST' });
    clearTimeout(S.timers.mod); pollMod();
  } catch (e) { S.mod.cancelRequested = false; S.mod.error_message = explain(e); renderMod(); }
}
async function decideMod(accept) {
  const before = currentVersionId();
  try {
    const d = await api(`/api/v28/projects/${pid()}/modifications/${encodeURIComponent(S.mod.id)}/${accept ? 'accept' : 'reject'}`,
      { method: 'POST', body: accept ? { message: 'accepted in workspace' } : { reason: 'rejected in workspace' } });
    S.mod = { ...S.mod, status: accept ? 'ACCEPTED' : 'REJECTED', promoted_version_id: d.version_id || d.promoted_version_id };
    renderMod();
    if (accept) {
      await loadVersions();
      S.lastChange = { before: S.mod.source_version_id || before, after: currentVersionId() };
      if (currentVersionId()) startPreview(currentVersionId());
      if (window.VE) VE.onChangeAccepted();
      // an addition's approval queued its build on the server, in the same step: here it is only followed
      if (d.build_modification_id) { S.mod = { id: d.build_modification_id, status: 'QUEUED', source_version_id: currentVersionId(), visual_edit: null }; renderMod(); pollMod(); }
    }
  } catch (e) {
    S.mod = { ...S.mod, status: 'ERROR', error_message: explain(e) }; renderMod();
    const added = S.mod.evidence && S.mod.evidence.game_addition;
    if (e.status === 409 && added && !added.proposal) pollMod();          // a built addition whose game changed meanwhile: the server says what was bought and whether the plan can go on
  }
}
// A proposal of an addition passed no checks: nothing was built yet
function reviewWords(m) {
  const added = m.evidence && m.evidence.game_addition;
  return t(added && added.proposal ? (added.kept ? 'modPlanAgain' : 'modPlanReview') : 'modReview');
}
// A question of an addition, in one paragraph: what is asked and that the next message answers it (the visual editor)
function questionWords(m) { return [t('modAsks') + modOutcomeView(m).text, t('modAnswerHint')(t('modifySend'))].join(' '); }
// The approved plan of an addition that can be offered once more (what it bought is used only by that): its digest, or ''.
function againOf(m) { return (m && m.evidence && m.evidence.game_addition && m.evidence.game_addition.again) || ''; }
// "Try again with the same plan": the server answers with a new estimate of that plan, and only accepting it buys. A new request
// that waits for his answer is refused first: he chose the other one.
async function retryAddition() {
  const digest = againOf(S.mod); const vid = currentVersionId();
  if (!digest || !vid || S.mod.sending) return;
  S.mod.sending = true; renderMod();
  try {
    if (S.mod.status === 'READY_FOR_REVIEW') await api(`/api/v28/projects/${pid()}/modifications/${encodeURIComponent(S.mod.id)}/reject`, { method: 'POST', body: { reason: 'the same plan again' } });
    const d = await api(`/api/v28/projects/${pid()}/versions/${encodeURIComponent(vid)}/modifications`, { method: 'POST', body: { followup: `[[148ai-game-add:${digest}]]` } });
    S.mod = { id: d.modification_id, status: 'QUEUED', source_version_id: vid, visual_edit: null };
    renderMod(); pollMod();
  } catch (e) { S.mod = { ...S.mod, sending: false, status: 'ERROR', error_message: explain(e) }; renderMod(); }
}
function againRow(m) {
  return againOf(m) ? [h('p', { class: 'hint' }, t('modAgainHint')), h('div', { class: 'row' }, h('button', { disabled: Boolean(m.sending), onclick: retryAddition }, t('modAgain')))] : [];
}
function renderMod() {
  $('modifyPanel').hidden = !currentVersionId();
  $('modifyBtn').disabled = modActive();
  const box = $('modifyState'); const m = S.mod;
  if (m && m.status === 'RIGHTS') {
    const w = S.rightsWaiting && S.rightsWaiting.change && S.rightsWaiting.project === S.projectId ? S.rightsWaiting : null;
    box.replaceChildren(...(w ? [rightsCard(w, () => renderMod(), () => sendModification(w.extra))] : []));
    return;
  }
  if (!m) { box.replaceChildren(); return; }
  const kids = [];
  if (m.status === 'READY_FOR_REVIEW') {
    const added = m.evidence && m.evidence.game_addition;
    kids.push(...((added && added.lines) || []).map((line) => h('p', {}, line)), h('p', {}, reviewWords(m)),
      m.classification ? h('p', { class: 'hint' }, `${t('classification')}: ${m.classification}`) : null,
      h('div', { class: 'row' }, h('button', { onclick: () => decideMod(true) }, t('accept')),
        h('button', { class: 'secondary', onclick: () => decideMod(false) }, t('reject'))), ...againRow(m));
  } else if (m.status === 'ACCEPTED') kids.push(h('p', { class: 'msg ok' }, t('modAccepted')));
  else if (m.status === 'KEPT') kids.push(h('p', { class: 'hint', role: 'status' }, m.said));
  else if (m.status === 'REJECTED') kids.push(h('p', { class: 'hint' }, t('modRejected')));
  else if (['FAILED', 'ERROR', 'CLARIFICATION_REQUIRED', 'NEEDS_CLARIFICATION', 'CONFLICT'].includes(m.status)) {
    const mv = modOutcomeView(m);
    if (mv.question) {          // a question of an addition: not a failure; what he wrote is shown, and his next message answers it
      kids.push(h('p', { class: 'msg ask' }, t('modAsks') + mv.text), m.asked_about ? h('p', { class: 'hint' }, t('modAskedAbout') + m.asked_about) : null, h('p', { class: 'hint' }, t('modAnswerHint')(t('modifySend'))));
      if (m.asked_about && $('followup').value.trim() === m.asked_about.trim()) $('followup').value = '';
    } else {
    kids.push(h('p', { class: 'msg' }, t('modFailed') + mv.text));
    kids.push(...againRow(m));
    }
    if (ownerView() && mv.raw) kids.push(h('p', { class: 'hint' }, `${t('ownerTech')}: ${mv.raw}`));
  }
  else if (m.status === 'CANCELLED') {
    const added = m.evidence && m.evidence.game_addition;
    kids.push(h('p', { class: 'hint' }, t('modCancelled')), added && added.receipt ? h('p', {}, added.receipt.text) : null, ...againRow(m));
  }
  else {
    kids.push(h('p', { class: 'hint' }, m.cancelRequested ? t('stopping') : t('modQueued')));
    if (m.id && ['QUEUED', 'RUNNING'].includes(m.status))
      kids.push(h('div', { class: 'row' }, h('button', { class: 'secondary danger', disabled: Boolean(m.cancelRequested), onclick: cancelMod }, t('stopChange'))));
  }
  if (m.log && m.log.length) kids.push(h('details', { class: 'live-log', open: true }, h('summary', {}, t('liveLog')),
    h('ol', {}, ...m.log.slice(-30).map(e => h('li', { class: `ev ${e.kind}` }, e.message)))));
  box.replaceChildren(...kids.filter(Boolean));          // a null among them would be written on the page as the word "null"
}

/* ---------- evidence ---------- */
// A check mark only for an explicit pass. A missing gate value, null, or a gate without a boolean verdict is NOT a
// pass (2026-10-30): it renders '—'. The rights gate reports publish_allowed instead of passed.
function gateMark(v) {
  const verdict = v && typeof v.passed === 'boolean' ? v.passed
    : v && typeof v.publish_allowed === 'boolean' ? v.publish_allowed : null;
  return verdict === true ? '✓' : verdict === false ? '✗' : '—';
}
// Gate names are labels like every other one (2026-10-30: the raw keys were printed). An unknown key keeps its
// name, so a new gate is never hidden.
function gateLabel(k) { return ((t('gateNames') || {})[k]) || k; }
// The build evidence's content calls (site_route.content_usage, #542): the tokens the content writing really used, as the
// platform measured them. A total the platform could not measure for every call is said so, never shown as 0. The cost
// is not shown: it is internal economics and the customer's view of the evidence does not carry it.
function contentUsageRows(ev) {
  const u = ev && ev.site_route && ev.site_route.content_usage;
  if (!u || typeof u !== 'object') return [];
  const n = v => Number.isInteger(v) && v >= 0;
  const text = n(u.input_tokens) && n(u.output_tokens)
    ? `${u.input_tokens.toLocaleString('en-US')} / ${u.output_tokens.toLocaleString('en-US')}` : t('tokensNotMeasured');
  return [h('dt', {}, t('tokens')), h('dd', { id: 'contentUsage' }, text)];
}
// The questions for the business owner's lawyer (warehouse 127): stored in the build evidence (site_route.legal.owner_questions),
// shown here to the account that owns the project, collapsed, with the domain file's own disclaimer. They are never on the
// published site. Nothing in them was checked against any law.
// A picture the customer asked for that was left out of the page (the owner, 2026-11-30: a secondary picture that does
// not match never stops the build; the customer is told which one, in their own words). Read from the image check's own rows.
function leftOutImageLines(ev) {
  const rows = ev && ev.capabilities && Array.isArray(ev.capabilities.image_match) ? ev.capabilities.image_match : [];
  return rows.filter(r => r && r.left_out === true && r.subject)
    .map(r => r.picture === 'logo' ? `${t('logoLeftOutPre')}"${r.subject}"${t('logoLeftOutPost')}`
      // the sentence says the real reason (law 6): a picture past the cap, or one nobody can check, is not "we could not make it"
      : r.why === 'game-art' ? `${t('imageGameArtPre')}"${r.subject}"${t('imageGameArtPost')}`
      : r.why === 'game-code' ? `${t('imageGameArtPre')}"${r.subject}"${t('imageGameCodePost')}`
      : r.why === 'over-cap' ? `${t('imageOverCapPre')}"${r.subject}"${t('imageOverCapPost')}`
      : r.why === 'unjudgeable' ? `${t('imageUnjudgeablePre')}"${r.subject}"${t('imageUnjudgeablePost')}`
      : `${t('imageLeftOutPre')}"${r.subject}"${t('imageLeftOutPost')}`);
}
// What a game has less of than the customer asked for (game_lines.py: more fighters than a game can hold, a fighter
// without a picture), already in the customer's language. Said in the ready message; a build without such lines shows nothing.
function gameLines(ev) {
  const last = ev && ev.behavior_acceptance && ev.behavior_acceptance.last;
  return last && Array.isArray(last.customer_lines) ? last.customer_lines.filter(x => typeof x === 'string' && x) : [];
}
// What was made original instead of a name, and what was used because the customer confirmed it is theirs (rights_meaning.py). A build with no recorded decision has none.
function rightsLines(ev) {
  const lines = ev && ev.rights_meaning && ev.rights_meaning.lines;
  const said = lines && (lines[S.lang] || lines.en);
  return Array.isArray(said) ? said.filter(x => typeof x === 'string' && x) : [];
}
// The brief judge's summary (brief_judge.py, OMNI_BRIEF_JUDGE, report only): what of the request was not seen, what could not be judged and which controls do not work, already
// in the build's language. A build it did not run on has none.
function judgeLines(ev) {
  const judge = ev && ev.brief_judge;
  return judge && Array.isArray(judge.lines) ? judge.lines.filter(x => typeof x === 'string' && x) : [];
}
// Where the app-style icon of the site comes from (the owner, 2026-11-30: a plain "אייקון" is the logo kit's icon). Said in
// plain words in the ready message: from the logo the customer uploaded, or from the brand logo that is not ready yet.
function iconFromLogoLine(ev) {
  const row = ev && ev.capabilities && ev.capabilities.icon_from_logo;
  if (!row || row.generated !== false) return '';
  return row.status === 'from_uploaded_logo' ? t('iconFromUploadedLogo')
    : row.status === 'awaiting_brand_logo_capability' ? t('iconFromBrandLogo') : '';
}
// The site's own pictures (site_art): when fewer arrived than were planned, the ready message says how many.
function pictureCountLines(ev) {
  const row = ev && ev.capabilities && ev.capabilities.site_art;
  if (!row || !(row.planned > row.delivered)) return [];
  return [t('fewPictures').replace('{k}', row.delivered).replace('{n}', row.planned)];
}
function leftOutImageRows(ev) {
  const lines = leftOutImageLines(ev);
  if (!lines.length) return [];
  return [h('dt', {}, t('imagesLeftOut')), h('dd', { id: 'imagesLeftOut' }, ...lines.map(l => h('p', { dir: 'auto' }, l)))];
}
function legalQuestionsRows(ev) {
  const q = ev && ev.site_route && ev.site_route.legal && ev.site_route.legal.owner_questions;
  const groups = q && Array.isArray(q.groups) ? q.groups.filter(g => g && Array.isArray(g.items) && g.items.length) : [];
  if (!groups.length) return [];
  return [h('dt', {}, t('legalQuestions')), h('dd', { id: 'legalQuestions' }, h('details', {},
    h('summary', {}, t('legalQuestions')),
    h('p', { lang: 'en', dir: 'ltr' }, q.disclaimer || ''),
    ...groups.flatMap(g => [h('h4', { lang: 'en', dir: 'ltr' }, g.heading || ''),
      h('ul', { lang: 'en', dir: 'ltr' }, ...g.items.map(i => h('li', {}, i)))])))];
}
function renderEvidence() {
  const panel = $('evidencePanel'); const ev = S.build && S.build.evidence;
  if (!ev || !isTerminal(S.build.status)) { panel.hidden = true; return; }
  panel.hidden = false;
  const gates = ev.gates || {};
  const gateText = Object.entries(gates).map(([k, v]) => `${gateLabel(k)}: ${gateMark(v)}`).join(', ') || t('none');
  const warnings = [];
  if (ev.capabilities && ev.capabilities.status && ev.capabilities.status !== 'VERIFIED') warnings.push(`capabilities: ${ev.capabilities.status}`);
  const row = (k, v) => [h('dt', {}, k), h('dd', {}, v)];
  $('evidenceBody').replaceChildren(
    h('dl', {},
      row(t('gates'), gateText),
      row(t('repairs')(S.build.repair_rounds ?? '—'), ''),
      row('billing', ev.billing || '—'),
      ...contentUsageRows(ev),
      ...leftOutImageRows(ev),
      ...legalQuestionsRows(ev),
      row(t('warnings'), warnings.join(', ') || t('none'))),
    h('pre', {}, JSON.stringify({ build_contract: ev.build_contract, infrastructure: ev.infrastructure, capabilities: ev.capabilities }, null, 2)));
}

/* ---------- download / publish ---------- */
async function downloadZip() {
  const vid = currentVersionId(); if (!vid) return;
  try {
    const res = await api(`/api/v28/projects/${pid()}/export?version_id=${encodeURIComponent(vid)}`, { raw: true });
    const blob = await res.blob();
    const a = h('a', { href: URL.createObjectURL(blob), download: `${S.projectId}-148ai.zip` });
    document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 4000);
  } catch (e) { $('publishNote').textContent = explain(e); }
}
function publishNotConfigured() { $('publishNote').textContent = t('publishNotConfigured'); $('publishNote').focus?.(); }

/* ---------- project dialog ---------- */
function openProjectDialog() {
  const p = S.projects.find(x => x.id === S.projectId);
  $('renameInput').value = p ? p.title : ''; $('newProjectInput').value = ''; $('projectMsg').textContent = '';
  $('archiveBtn').disabled = !p; $('renameBtn').disabled = !p;
  $('deleteProjectBtn').disabled = !p;
  $('projectDialog').showModal();
}
async function dialogAction(fn, okKey) {
  const msg = $('projectMsg'); msg.className = 'msg'; msg.textContent = '';
  try { await fn(); msg.className = 'msg ok'; msg.textContent = t(okKey); }
  catch (e) { msg.textContent = explain(e); }
}


/* ---------- conversation (Unified Conversation OS) ---------- */
const convPath = () => `/api/v28/projects/${pid()}/conversation`;
// owner 2026-12-06: the conversation is in the language the customer WROTE. The screen's picker is never sent as the
// conversation's language (its default, Hebrew, made an Arabic or English request answer in Hebrew); what is sent is the
// language the server itself reported for this conversation (view.language), and nothing before the first answer.
// review 2026-12-06 (B1 part 2): a language the customer PICKED while this project is open (the picker) is sent as the explicit
// `lang`, and the server keeps it for the conversation from then on; a choice SAVED by an earlier visit sets the screen's language only and never
// decides a conversation (an Arabic brief is answered in Arabic for everyone); otherwise the language the server reported for this conversation
const convLangQuery = () => { const l = S.langPicked ? S.lang : S.convLang; return l ? `lang=${encodeURIComponent(l)}` : ''; };
// Gate 1 has its own route: approving the spec is not a chat message (an empty message is refused as empty_message).
const specApprovalPath = () => `/api/v28/projects/${pid()}/spec-approval`;
// Warehouse 128: a draft read from the customer's file is approved or discarded by its fingerprint, on its own route.
const readingPath = (fingerprint, verb) => `/api/v28/projects/${pid()}/readings/${encodeURIComponent(fingerprint)}/${verb}`;
// One source of truth for the approval state (the owner, 2026-11-16; production 11:10-11:11 the same day): the panel's
// plan was fetched while the spec was still waiting for approval, and stayed on screen after the chat approved it --
// the chat said "approve the budget" while the panel still said "the spec is not approved" and offered that button
// again. A plan that waits on an approval is dropped the moment the conversation moves past it, and fetched again.
const APPROVAL_STATE_BLOCKERS = ['spec_not_approved', 'plan_not_verified', 'approval_state_unavailable', 'brief_stale'];
function planWaitsOnApproval(p) {
  return Boolean(p) && (p.blockers || []).some(b => APPROVAL_STATE_BLOCKERS.includes(b.code));
}
function applyConversation(view) {
  // owner 2026-12-06: the screen (cards, chips, step titles) is in the language the customer wrote, like the bot's words; a
  // language the customer picked on purpose (the picker) stays. Not saved: another project may be in another language.
  S.convLang = view.language in LANGS ? view.language : null;
  if (S.convLang && S.convLang !== S.lang && !S.langPicked) { S.lang = S.convLang; applyLang(); }
  if (view.discovery && S.disc && view.discovery.brief.revision !== S.disc.brief.revision) S.plan = null;
  const moved = (view.plan_id || null) !== ((S.chat && S.chat.plan_id) || null)
    || ((view.turn && view.turn.actions) || []).some(a => a.type === 'approve_build');
  if (moved && planWaitsOnApproval(S.plan)) S.plan = null;
  S.chat = keepLoadedOlder(view);
  updateChatCount();
  if (view.discovery) S.disc = view.discovery;
  S.arch = view.plan || null;
  renderChat(); renderDiscovery(); renderArch(); renderTabs();
  const acts = (view.turn && view.turn.actions) || [];
  // A complete, buildable brief: fetch the real quote (free; nothing is reserved).
  if (S.disc && S.disc.complete && !S.plan && !S.updatingAnswers) requestBriefPlan(false);
}
// Only a server that does not have the conversation (503 conversation_not_ready: migration pending) switches to
// the guided questionnaire. Anything else -- a network blip, a timeout, a 500 -- is shown with a retry, and the
// conversation stays the mode (2026-10-30: any error used to switch for the whole session).
function conversationNotInstalled(e) {
  return e instanceof ApiError && e.status === 503 && !!e.detail && e.detail.error === 'conversation_not_ready';
}
async function restoreConversation() {
  const project = S.projectId;     // the requirements belong to the project they were read for (Michael 2026-11-13)
  try { const view = await api(`${convPath()}?${convLangQuery()}`); if (stillOn(project)) applyConversation(view); }
  catch (e) {
    if (!stillOn(project)) return;
    if (!conversationNotInstalled(e)) {
      S.chat = { messages: [], unavailable: explain(e), retry: true };
      renderChat(); renderTabs();
      return;
    }
    // Conversation storage missing (migration pending): say so and keep the guided
    // questionnaire (the /discovery flow) working underneath.
    S.chat = { messages: [], unavailable: explain(e), fallback: true };
    try { const disc = await api(`${discPath()}?lang=${S.lang}`); if (!stillOn(project)) return; S.disc = disc; }
    catch { S.disc = null; }
    renderChat(); renderDiscovery(); renderTabs();
  }
}
let chatBusy = false;
// The status line of the message on its way (E06). It is outside the thread (role=log), so a stage never makes a screen reader
// read the conversation again, and it is written only when its words change. The stages are the server's own records
// (GET .../conversation/progress); the reply is shown only by applyConversation, whole, after the server checked it.
const CHAT_PROGRESS_FIRST_MS = 600, CHAT_PROGRESS_EVERY_MS = 1500, CHAT_PROGRESS_MAX = 80;
const CHAT_STAGES = { received: 'chatStReceived', queued: 'chatStQueued', answering: 'chatStAnswering', preparing: 'chatStPreparing', answered: 'chatStPreparing' };
function renderChatStatus() {
  const line = $('chatStatus'), turn = S.inFlight;
  if (!line) return;
  const words = turn && turn.stage && turn.project === S.projectId ? t(turn.stage) : '';
  if (line.textContent === words) return;
  line.textContent = words; line.hidden = !words;
}
function chatStage(turn, key) { turn.stage = key; renderChatStatus(); }
// One follower at a time: a new one (before a resend) replaces the one before it, and they share the turn's count of reads.
async function followTurn(turn, url) {
  const me = turn.follower = (turn.follower || 0) + 1;
  const current = () => S.inFlight === turn && turn.follower === me;
  turn.reads = turn.reads || 0;
  const reported = () => turn.stage !== 'chatStSending' && turn.stage !== 'chatStRetrying';      // the server has said it has the message
  for (let n = 0; turn.reads < CHAT_PROGRESS_MAX; n++) {
    await new Promise(r => setTimeout(r, n ? CHAT_PROGRESS_EVERY_MS : CHAT_PROGRESS_FIRST_MS));
    if (!current()) return;
    if (document.visibilityState === 'hidden') continue;
    turn.reads += 1;
    let key = 'chatStWaiting';                            // not known right now: only what is certain is said
    try {
      const stage = (await api(url)).stage;
      if (stage === 'unknown') continue;                  // the server has no such message yet: "sending" or "dropped" is still true
      key = CHAT_STAGES[stage] || key;
    } catch {                                             // a failed read ends the asking; a resend starts it again
      if (current() && reported()) chatStage(turn, key);
      return;
    }
    if (!current()) return;
    chatStage(turn, key);
  }
  // the reads are used up: a stage read long ago is not said as if it were still so
  if (current() && reported()) chatStage(turn, 'chatStWaiting');
}
function whenVisible() {
  if (document.visibilityState !== 'hidden') return Promise.resolve();
  return new Promise(r => document.addEventListener('visibilitychange', function f() {
    if (document.visibilityState !== 'hidden') { document.removeEventListener('visibilitychange', f); r(); }
  }));
}
// The element is always on the page and only its words change, once at the start and once at the end, so a screen reader says it once.
function showAnswering() {
  const el = $('chatAnswering'), words = S.inFlight && S.inFlight.project === S.projectId ? t('chatAnswering') : '';
  if (el && el.textContent !== words) el.textContent = words;
}
let busyNotice = '';      // the exact words shown: the answer may change the language of the screen before they are cleared
async function sendChat(body, shownText, path) {
  if (!S.projectId) return false;
  // the owner, 2026-12-11: a second click while the first message is answered is said, never a silent nothing
  if (chatBusy) { $('composerMsg').textContent = busyNotice = t('chatStillAnswering'); return false; }
  const retrySignature=JSON.stringify([S.projectId,body]);
  if(!S.chatRetry || S.chatRetry.signature!==retrySignature)S.chatRetry={signature:retrySignature,key:newKey()};
  chatBusy = true; $('chatSend').disabled = true; $('composerMsg').textContent = '';
  const project = S.projectId;
  const turn = S.inFlight = { project, text: String(body.message || '').trim() };
  showAnswering();
  chatStage(turn, 'chatStSending');
  const progressUrl = `${convPath()}/progress?request_key=${encodeURIComponent(S.chatRetry.key)}`;
  followTurn(turn, progressUrl);
  voiceStop();
  const pending = shownText ? { role: 'customer', content: shownText, pending: true } : null;
  try {
    // inside the try (2026-12-11): a drawing error here used to leave chatBusy set for the rest of the visit, and every
    // button that sends (approve, answers, readings) then did nothing, with no request and no message
    if (pending) { S.chat = S.chat || { messages: [] }; S.chat.messages = [...(S.chat.messages || []), pending]; renderChat(); }
    const url = `${(path || convPath)()}?${convLangQuery()}`, payload = { ...body, request_key: S.chatRetry.key };
    let view;
    // 2026-11-09: iOS Safari drops an open request when the page goes to the background (switching apps to take a
    // screenshot), and the customer saw "no connection" although the server had answered. The send is idempotent
    // per request_key, so a dropped request is re-sent quietly with the SAME key -- after the page is visible
    // again -- and the server returns the answer it already stored instead of asking the model twice.
    for (let attempt = 0; ; attempt++) {
      try { view = await api(url, { method: 'POST', body: payload }); break; }
      catch (err) {
        if (err.status !== 0 || err.detail === 'timeout' || attempt >= 3) throw err;
        chatStage(turn, 'chatStRetrying');
        await whenVisible();
        await new Promise(r => setTimeout(r, 1500 * (attempt + 1)));
        followTurn(turn, progressUrl);                    // asked about again from the resend on
      }
    }
    S.chatRetry=null;
    if (body.message && (voiceStored() || {}).project === project) voiceForget();   // whatever it said: it was sent
    // review F5 (2026-11-22): the customer moved to another project while this was in flight -- the reply is that
    // project's, shown when it is opened again; this composer and this view are not touched
    if (S.projectId !== project) { if ((projectDrafts.get(project) || '').trim() === S.inFlight.text) projectDrafts.delete(project); return true; }
    S.forceScroll = true;
    applyConversation(view);
    // only what was sent leaves the box: words written while the answer was on its way are the next message (2026-12-25)
    if (body.message && $('chatInput').value.trim() === String(body.message).trim()) $('chatInput').value = '';
    autoGrow();
    if (S.projectId === project) setComposerExpanded(false);
    return true;
  } catch (e) {
    if (pending && S.chat && S.chat.messages) { S.chat.messages = S.chat.messages.filter(m => m !== pending); try { renderChat(); } catch { /* said below */ } }
    $('composerMsg').textContent = explain(e);
    return false;
  } finally {
    chatBusy = false; S.inFlight = null; renderChatStatus(); $('chatSend').disabled = false;
    showAnswering();
    // review of #724: the "still answering" notice of a click made meanwhile ends with the answer (an error says its own)
    if (busyNotice && $('composerMsg').textContent === busyNotice) $('composerMsg').textContent = '';
    busyNotice = '';
  }
}
async function submitChat(e) {
  const kept = S.voiceAside = voiceKept();   // a recording that still waits for its words is not lost to a typed message
  try { await submitText(e); } finally { S.voiceAside = null; voiceBack(kept); }
}
async function submitText(e) {
  if (e) e.preventDefault();
  const text = $('chatInput').value.trim();
  const images = window.VE ? VE.pendingCount() : 0;
  if (voiceKept() && voiceSession.words) { if (!chatBusy) voicePut(voiceSession); return; }   // ready and not yet in the box: put there, to be read before they are sent
  if (text && voiceBusy() && voiceSession.listening && !voiceSession.rec) voiceDrop();   // the permission is still asked: nothing was said, so the typed text goes
  if (voiceBusy()) { voiceStop(); return; }   // still recording or transcribing: the words come first, and the person sends them
  if (!text && !images) return;
  voiceDrop();                        // the text to send is taken: nothing heard after this may land in the box
  if (!S.projectId) {
    // the first message of a new conversation creates its project, named from the message (the owner, 2026-11-22);
    // the attached images stay attached through the switch to the new project (VE.reset)
    if (S.creatingProject) return;
    S.creatingProject = true; S.keepAttachments = true;
    try { await createProject(titleFrom(text)); }
    catch (err) { $('chatInput').value = text; autoGrow(); $('composerMsg').textContent = explain(err); return; }
    finally { S.creatingProject = false; S.keepAttachments = false; }
    if (S.projectId !== S.createdProject) {        // moved to another project while the new one loaded: its first words are its draft, and nothing is sent here
      if (text) projectDrafts.set(S.createdProject, text);
      if (window.VE) VE.clearPending();
      return;
    }
    if (S.voiceAside && !S.voiceAside.project) S.voiceAside.project = S.projectId;
    const kept = voiceStored();         // words dictated before the project existed are now its draft
    if (kept && kept.project === '') voiceStore(kept.text, S.projectId);
  }
  if (S.chat && S.chat.fallback && !images) { startGuidedFallback(text); return; }
  let ids = [];
  const project = S.projectId;
  if (images) {
    S.uploading = true;
    try { ids = await VE.uploadPending(); }
    catch (err) { $('composerMsg').textContent = explain(err); return; }
    finally { S.uploading = false; }
    // null: moved to another project while the pictures went up. The words stayed the draft of their own project, and nothing is sent
    if (!ids || (!text && !ids.length)) return;
  }
  const sent=await sendChat({ message: text, ...(ids.length ? { attachment_ids: ids } : {}) }, text || `📎 ${ids.length}`);
  if (sent && ids.length && window.VE) VE.clearPending(ids);
  // a send that failed gives the words back to the box (the project switch above had emptied it)
  // and before the words written meanwhile, never instead of them; after a move to another project they are the draft of their own
  if (sent || !text) return;
  const elsewhere = S.projectId !== project, now = (elsewhere ? projectDrafts.get(project) : $('chatInput').value) || '';
  // still there as a line, or as the start of a line that was written further; a short answer that is only part of another word is not
  if (`\n${now.trim()}\n`.split(`\n${text}`).slice(1).some(rest => /^[\s\p{P}]/u.test(rest))) return;
  const kept = now.trim() ? `${text}\n${now}` : text;
  if (elsewhere) projectDrafts.set(project, kept); else { $('chatInput').value = kept; autoGrow(); }
}
async function startGuidedFallback(text) {
  // Only when the conversation API is not installed here: the existing guided
  // discovery (brief revisions, approval, plan) takes the request instead.
  $('composerMsg').textContent = '';
  try {
    S.disc = await api(`${discPath()}?lang=${S.lang}`, { method: 'POST', body: { prompt: text, mode: 'guided', request_key: newKey() } });
    S.chat.messages = [...S.chat.messages, { role: 'customer', content: text },
      { role: 'assistant', content: t('fallbackNote') }];
    $('chatInput').value = '';
    voiceDrop(); voiceForget();      // the guided questions took the words
    setComposerExpanded(false);
    renderChat(); renderDiscovery(); openTab('req');
    if (S.disc.complete) await requestBriefPlan(true);
  } catch (e) { $('composerMsg').textContent = explain(e); }
}
function answerQuick(q, value, label) {
  if (S.chat && S.chat.fallback) { sendAnswers({ [q.id]: value }); return; }   // guided flow (no conversation API here)
  sendChat({ answers: { [q.id]: value } }, label);
}
function quickReplies(questions, said) {
  // the message already asks the question in words (supervisor._label_carries_its_question): the card adds the buttons only
  return h('div', { class: 'quick' }, questions.map(q => h('div', {},
    q.text && !String(said || '').includes(q.text) ? h('div', { class: 'qq' }, q.text) : null,
    h('div', { class: 'opts' },
      ...(q.kind === 'choice' ? q.options.map(o => h('button', { type: 'button', onclick: () => answerQuick(q, o.value, o.label) },
        o.label, q.suggested === o.value ? ' ✓' : '')) : []),
      q.delegable ? h('button', { type: 'button', class: 'del', onclick: () => answerQuick(q, '__delegate__', t('delegateShort')) }, t('delegateShort')) : null))));
}
// owner 2026-11-16: the approval screen offers each window with its one-sentence benefit; the customer approves (ticks)
// or rejects (leaves unticked) each one. read() is what the approval sends: every offered window, true or false.
function windowsChoice(offer) {
  if (!offer || !offer.length) return { node: null, read: () => undefined };
  const boxes = offer.map(w => h('input', { type: 'checkbox', checked: w.state === 'approved', 'data-window': w.id }));
  const node = h('fieldset', { class: 'windowsChoice' }, h('legend', {}, t('windowsTitle')),
    h('p', { class: 'hint' }, t('windowsHint')),
    ...offer.map((w, i) => h('label', { class: 'windowOpt', 'data-window': w.id }, boxes[i],
      h('span', { class: 'wtext' }, h('b', {}, w.label), h('span', { class: 'benefit' }, w.benefit)))));
  return { node, read: () => Object.fromEntries(offer.map((w, i) => [w.id, Boolean(boxes[i].checked)])) };
}
function actionButtons(actions) {
  const out = [];
  for (const a of actions || []) {
    if (a.type === 'edit_requirements') out.push(h('button',{type:'button',class:'secondary',onclick:beginBriefEdit},t('editAll')));
    // #339 (Michael 2026-11-13): a blocked customer decision links straight to the Requirements tab
    if (a.type === 'open_requirements') out.push(h('button',{type:'button',class:'primary',onclick:beginBriefEdit},t('openRequirements')));
    if (a.type === 'approve_spec') {
      // Michael 2026-11-10 condition 3: an incomplete fact canon needs an explicit tick before the spec is approved.
      const incomplete = a.canon && a.canon.status === 'CANON_INCOMPLETE';
      const wins = windowsChoice(a.windows);
      if (wins.node) out.push(wins.node);
      const btn = h('button', { type: 'button', disabled: incomplete, onclick: () => sendChat(
        { brief_fingerprint: a.brief_fingerprint, canon_ack: incomplete ? Boolean(box && box.checked) : false,
          windows: wins.read() },
        t('actApproveSpec'), specApprovalPath) }, t('actApproveSpec'));
      const box = incomplete ? h('input', { type: 'checkbox', id: 'canonAck', onchange: (e) => { btn.disabled = !e.target.checked; } }) : null;
      if (incomplete) out.push(h('label', { class: 'canonAck', for: 'canonAck' }, box, ' ', t('canonAck')));
      out.push(btn);
    }
    // warehouse 128: the customer saw the draft in the message above; nothing enters the request until they approve it
    if (a.type === 'approve_reading') out.push(h('button', { type: 'button', class: 'primary', onclick: () => sendChat(
      {}, t('actApproveReading'), () => readingPath(a.draft_fingerprint, 'approve')) }, t('actApproveReading')));
    if (a.type === 'discard_reading') out.push(h('button', { type: 'button', class: 'secondary', onclick: () => sendChat(
      {}, t('actDiscardReading'), () => readingPath(a.draft_fingerprint, 'discard')) }, t('actDiscardReading')));
    if (a.type === 'show_plan') out.push(h('button', { type: 'button', class: 'secondary', onclick: () => { if (S.plan) openTab('plan'); else requestBriefPlan(true); } }, t('actShowPlan')));
    // warehouse 69 (A0): a type without an output profile was refused; the one action is to describe a site or app instead
    // the owner, 2026-12-05: "I press it and nothing happens" -- focusing the box changed nothing visible on a phone. The
    // button now starts the sentence for the customer, in the box, with the cursor after it.
    if (a.type === 'describe_web_instead') out.push(h('button', { type: 'button', class: 'primary', onclick: () => {
      const i = $('chatInput'); if (!i) return;
      i.value = t('describeWebStart'); i.dispatchEvent(new Event('input', { bubbles: true }));
      i.scrollIntoView({ block: 'center' }); i.focus(); i.setSelectionRange(i.value.length, i.value.length);
    } }, t('actDescribeInstead')));
    // warehouse 77c: the failed build's action returns to approval and carries a trusted saved checkpoint when available
    if (a.type === 'retry_build') out.push(h('button', { type: 'button', class: 'primary', onclick: () => retryBuild(a.resume_from_build_id) }, t('actRetryBuild')));
    if (a.type === 'approve_build') {
      const done = Boolean(usedApproval() && usedApproval().brief_revision >= a.brief_revision);
      out.push(done ? h('button', { type: 'button', class: 'secondary approvalDone', disabled: true }, t('approvalDone'))
        : h('button', { type: 'button', onclick: async () => { if (!S.plan) await requestBriefPlan(); openTab('plan'); const b = $('confirmBtn'); if (b) b.focus(); } }, t('actApprove')));
    }
    // warehouse 124: the fix a screenshot round found; the edits are the server's own record, applied only after this click,
    // through the same change pipeline and its checks
    if (a.type === 'apply_shot_fix') {
      const current = !a.version_id || a.version_id === currentVersionId();
      out.push(h('button', { type: 'button', class: 'primary', disabled: modActive() || !current,
        onclick: () => { $('followup').value = t('shotFixFollowup'); openTab('change'); sendModification({ shot_fix: a.fingerprint }); } }, a.label || t('actConfirmMod')));
      if (!current) out.push(h('p', { class: 'hint', dir: 'auto' }, t('shotOldVersion')));
    }
    if (a.type === 'confirm_modification') out.push(h('button', { type: 'button', disabled: modActive() || !currentVersionId(),
      onclick: () => { $('followup').value = a.request; openTab('change'); sendModification(a.attachment_ids && a.attachment_ids.length ? { attachment_ids: a.attachment_ids } : null); } }, t('actConfirmMod')));
  }
  return out.length ? h('div', { class: 'acts' }, out) : null;
}
// "זה מה שנבנה": the spec rows, the business details as the customer wrote them, notes, price and the next step
function specCard(card) {
  const rows = list => h('dl', { class: 'specRows' }, list.map(r => h('div', {},
    h('dt', {}, r.label), h('dd', { dir: 'auto' }, r.value, r.default ? h('span', { class: 'pill' }, t('specDefault')) : null))));
  return h('section', { class: 'specCard', 'aria-label': t('specTitle') },
    h('header', { class: 'specBar' }, h('strong', {}, t('specYours')), h('span', { class: 'pill warn' }, card.stage)),
    h('div', { class: 'specBody' },
      h('div', { class: 'specMain' },
        h('h2', {}, t('specTitle')),
        (card.rows || []).length ? rows(card.rows) : null,
        (card.facts || []).length ? h('h3', {}, t('specFacts')) : null,
        (card.facts || []).length ? rows(card.facts) : null,
        ...(card.notes || []).map(n => h('p', { class: 'specNote', dir: 'auto' }, n))),
      h('aside', { class: 'specSide' },
        card.price ? h('div', { class: 'inset fire' }, h('h3', {}, t('specPrice')), h('p', {}, card.price)) : null,
        card.next ? h('div', { class: 'inset' }, h('h3', {}, t('specNext')), h('p', {}, card.next)) : null)));
}
/* ---------- direction sketch (S6.3): the card ---------- */
// The server only OFFERS a sketch in a turn (action direction_sketch); this card asks for it once, shows its page in a
// sandboxed frame at once (structure, colours, fonts, outline: free, no model), polls for the words a bounded number of
// times and says in text what is still a placeholder. It has no approve button: the customer answers in the chat, and the
// two approvals of the build stay where they were. Warehouse 124's rules: a card in the conversation with a phone / desktop
// switch, not a separate screen and not a frame that takes the conversation over.
const SKETCH_POLL_MS = 2000, SKETCH_POLL_MAX = 60;
function sketchState(fp) {
  S.sketches = S.sketches || {};
  return S.sketches[fp] || (S.sketches[fp] = { fp, id: null, view: null, error: null, polls: 0, creating: false,
    device: 'phone', frameKey: 0, nodes: null, timer: null });
}
function sketchWordsLine(st) {
  const v = st.view;
  if (!v) return '';
  if (v.state === 'pending') return st.polls >= SKETCH_POLL_MAX ? t('sketchWordsLate') : t('sketchWordsPending');
  if (v.state === 'written') return t('sketchWordsWritten');
  return t('sketchWordsPlaceholders');
}
function sketchSummaryRows(v) {
  const d = v.direction || {};
  const colours = ['--color-primary', '--color-bg', '--color-surface', '--color-text'].map(k => (d.colours || {})[k]).filter(Boolean);
  const swatches = h('span', { class: 'sketchSwatches' }, colours.map(c => {
    const sw = h('i', { class: 'sw', 'aria-hidden': 'true' });
    sw.style.setProperty('background', c);
    return sw;
  }), h('span', { class: 'sr' }, colours.join(' ')));
  return [[t('sketchColours'), swatches], [t('sketchFonts'), (d.fonts || []).join(' · ')],
          [t('sketchSections'), (d.outline || []).join(' · ')]];
}
function updateSketchDom(st) {
  const n = st.nodes;
  if (!n) return;
  n.state.textContent = st.error ? t('sketchError') : sketchWordsLine(st);
  if (st.view && n.frame && n.frame.dataset.key !== String(st.frameKey)) {         // the words arrived: the frame loads again
    n.frame.dataset.key = String(st.frameKey);
    n.frame.src = `/api/v28/projects/${pid()}/sketches/${encodeURIComponent(st.id)}/page?v=${st.frameKey}`;
  }
  if (n.frame) n.frame.className = `sketchFrame ${st.device}`;
  if (n.pay) {
    const priced = Boolean(st.view && st.view.price && ['structure', 'failed'].includes(st.view.state));
    n.pay.hidden = !priced;
    if (priced) n.pay.textContent = t('sketchPay')(st.view.price.credits);
  }
  if (n.payError) { n.payError.textContent = st.payError || ''; n.payError.hidden = !st.payError; }
  for (const [dev, btn] of Object.entries(n.devices || {})) btn.setAttribute('aria-pressed', String(dev === st.device));
}
async function pollSketch(st) {
  st.polls += 1;
  const project = S.projectId;
  try {
    const d = await api(`/api/v28/projects/${pid()}/sketches/${encodeURIComponent(st.id)}`);
    if (!stillOn(project)) return;
    if (d.sketch.state !== st.view.state) st.frameKey += 1;
    st.view = d.sketch;
  } catch (e) { /* the next poll tries again; the bound below ends it */ }
  updateSketchDom(st);
  scheduleSketchPoll(st);
}
function scheduleSketchPoll(st) {
  clearTimeout(st.timer);
  if (st.id && st.view && st.view.state === 'pending' && st.polls < SKETCH_POLL_MAX) st.timer = setTimeout(() => pollSketch(st), SKETCH_POLL_MS);
}
async function ensureSketch(a) {
  const st = sketchState(a.direction_fp);
  if (st.id || st.creating || st.error) return;                  // once per offer (a guard, as accessPending)
  st.creating = true;
  const project = S.projectId;
  try {
    const d = await api(`/api/v28/projects/${pid()}/sketches`, { method: 'POST', body: { brief_revision: a.brief_revision } });
    if (!stillOn(project)) return;
    st.id = d.sketch.id; st.view = d.sketch; st.frameKey += 1;
  } catch (e) { st.error = explain(e); }
  finally { st.creating = false; }
  renderChat();
  scheduleSketchPoll(st);
}
// New words for a further sketch cost one credit (the owner, 2026-11-27: charged only for new wording). The button names the
// price; the request carries it as price_ack, and the server refuses a price that is not its own (409), or a plan with no
// credit left (402): nothing is spent in either case. Re-drawing with another colour, font or order is never charged.
async function payForSketchWords(st, a) {
  if (st.paying || !st.view || !st.view.price) return;           // one click at a time
  st.paying = true;
  const project = S.projectId;
  try {
    const d = await api(`/api/v28/projects/${pid()}/sketches`, { method: 'POST', body: { brief_revision: a.brief_revision, price_ack: st.view.price.credits } });
    if (!stillOn(project)) return;
    st.view = d.sketch; st.frameKey += 1; st.polls = 0; st.payError = null;
  } catch (e) {
    st.payError = e && e.status === 402 ? t('sketchNoCredits') : e && e.status === 409 && e.detail && e.detail.error === 'price_changed' ? t('sketchPriceChanged') : explain(e);
  } finally { st.paying = false; }
  updateSketchDom(st);
  scheduleSketchPoll(st);
}
// The owner's hero preview (owner 2026-12-18; omni_prod/game_hero_preview.py): under a message that carries ONE picture, only when the server says this account
// gets it (OMNI_GAME_FREE_ART=owner, the owner's account); for everyone else nothing is drawn. One request, kept per photo: the build does not pay again.
const heroState = {};
let heroOwner = false;      // the server said once that this account gets the card: only then is a failure of the question shown
// the hero comes on flat green (#00ff00); the game keys it out, so the card shows the figure the same way (a canvas copy, the stored picture is not touched)
function keyOutGreen(ev) {
  const img = ev.target;
  if (img.dataset.keyed || !img.naturalWidth) return;
  try {
    const c = document.createElement('canvas'); c.width = img.naturalWidth; c.height = img.naturalHeight;
    const g = c.getContext('2d'); g.drawImage(img, 0, 0);
    const d = g.getImageData(0, 0, c.width, c.height), px = d.data;
    for (let i = 0; i < px.length; i += 4) if (px[i + 1] > 200 && px[i] < 90 && px[i + 2] < 90) px[i + 3] = 0;
    g.putImageData(d, 0, 0);
    img.dataset.keyed = '1'; img.src = c.toDataURL('image/png');
  } catch (e) { /* the picture stays as it came: the preview is still shown */ }
}
function heroStateOf(id) {
  const st = heroState[id] || (heroState[id] = { status: 'unknown' });
  if (st.status === 'unknown') {
    st.status = 'checking';
    const again = () => { renderChat(); if (S.photoWaiting) renderPlan(); };
    api(`/api/v28/projects/${pid()}/game-hero-preview?attachment_id=${encodeURIComponent(id)}`).then(r => {
      st.status = r && r.enabled && r.question ? 'idle' : 'off'; st.question = r && r.question; st.choice = (r && r.choice) || null; st.final = Boolean(r && r.final); if (st.status === 'idle') heroOwner = true; again(); })
      .catch(e => { st.status = e && e.status === 404 ? 'off' : 'unread'; st.error = explain(e); again(); });
  }
  return st;
}
// The question about a photo of a person (omni_prod/photo_consent.py): asked before the photo is sent to be drawn. The words, the box and the three answers are the server's, so what
// was shown is what is recorded. The box is never ticked in advance, and without it only the refusal can be pressed.
function photoQuestion(id, st, done) {
  const q = st.question.text[S.lang] || st.question.text.en, box = h('input', { type: 'checkbox', class: 'consentBox' });
  box.checked = st.ticked === true;      // the customer's own tick, kept when the conversation is drawn again; it starts empty and is dropped with every answer
  const answer = async (choice) => {
    for (const b of buttons) b.disabled = true;
    try {
      const r = await api(`/api/v28/projects/${pid()}/game-hero-preview/consent`, { method: 'POST',
        body: { attachment_id: id, choice, confirmed: box.checked, version: st.question.version, lang: st.question.text[S.lang] ? S.lang : 'en' } });
      st.choice = r.choice; st.error = null; st.ticked = false; if (!['shown', 'approved'].includes(st.status)) st.status = 'idle';
      st.stopped = r.build || null;
    } catch (e) { st.error = explain(e); }
    done();
  };
  const buttons = ['video', 'draw', 'none'].map(c => h('button', { type: 'button', class: c === 'video' ? 'primary' : 'secondary', 'data-choice': c, disabled: c !== 'none' && !box.checked, onclick: () => answer(c) }, q.choices[c]));
  box.addEventListener('change', () => { st.ticked = box.checked; for (const b of buttons.slice(0, 2)) b.disabled = !box.checked; });
  return h('div', { class: 'photoQuestion' }, h('strong', {}, q.title), ...q.lines.map(x => h('p', {}, x)),
    S.build && !isTerminal(S.build.status) ? h('p', { class: 'hint' }, t('consentWillStop')) : null,
    h('label', { class: 'consentLabel' }, box, h('span', {}, q.box)),
    st.error ? h('p', { role: 'alert', class: 'hint', dir: 'auto' }, st.error) : null, h('div', { class: 'actions' }, buttons));
}
// The one card about rights: every open item with its two answers. The words are the server's, so what was shown is what is recorded. With the last item answered the
// build or the change goes on by itself.
function rightsCard(w, redraw, go) {
  const card = w.card, q = card.text[S.lang] || card.text.en, lang = card.text[S.lang] ? S.lang : 'en';
  // the card leaves the screen first: when the build or the change cannot start now (the plan changed, the box was emptied), what is on the screen says so and nothing stays locked
  const leave = words => { S.rightsWaiting = null; if (w.change) S.mod = words ? { status: 'KEPT', said: words } : null; else S.buildAdmissionError = words; redraw(); go(); };
  const pick = async (i, choice) => {
    w.picked[i] = choice; w.error = '';
    if (card.items.some(x => !w.picked[x.i])) { redraw(); return; }
    w.busy = true; redraw();
    try {
      await api(`/api/v28/projects/${encodeURIComponent(w.project)}/rights-answer`, { method: 'POST', body: { digest: card.digest, basis: card.basis, version: card.version, lang, answers: w.picked } });
      if (S.rightsWaiting !== w || !stillOn(w.project)) return;
      leave(q.kept);
    } catch (e) { w.busy = false; w.picked = {}; w.error = explain(e); redraw(); }
  };
  return h('section', { class: 'heroCard rightsCard', 'aria-label': q.title }, h('div', { class: 'photoQuestion' }, h('strong', {}, q.title),
    card.basis === 'floor' ? h('p', { class: 'hint' }, q.failed) : null,
    ...card.items.map(x => h('div', { class: 'rightsItem', role: 'group' }, h('p', { dir: 'auto' }, q.ask[x.kind].replace('{quote}', () => x.quote)),
      h('div', { class: 'actions' }, Object.entries(q.choices[x.kind] || q.choices.other).map(([choice, label], n) => h('button', { type: 'button', class: n ? 'secondary' : 'primary', 'data-rights': `${x.i}:${choice}`,
        'aria-pressed': String(w.picked[x.i] === choice), disabled: Boolean(w.busy), onclick: () => pick(x.i, choice) }, label))))),
    h('p', { class: 'hint' }, `${q.free} ${q.record} ${q.edit}`), w.error ? h('p', { role: 'alert', class: 'hint', dir: 'auto' }, w.error) : null,
    card.can_retry ? h('div', { class: 'actions' }, h('button', { type: 'button', class: 'secondary', disabled: Boolean(w.busy), onclick: () => leave('') }, q.again)) : null));
}
// the question could not be read: said, with a way to ask for it again (never silently missing)
function heroUnread(id, st) {
  return h('section', { class: 'heroCard', 'aria-label': t('heroTitle') }, h('p', { role: 'alert', class: 'hint', dir: 'auto' }, st.error || ''),
    h('button', { type: 'button', class: 'secondary', onclick: () => { delete heroState[id]; heroStateOf(id); renderChat(); if (S.photoWaiting) renderPlan(); } }, t('tryAgain')));
}
// the same question beside the build's approval, when the server stopped the build for it (the photo may be in a message with several pictures, which has no card)
function photoWaitingCard(id) {
  const st = heroStateOf(id);
  if (!st.question && !st.error) return null;
  if (!st.question) return heroUnread(id, st);
  return h('section', { class: 'heroCard', 'aria-label': (st.question.text[S.lang] || st.question.text.en).title }, photoQuestion(id, st, () => {
renderChat(); renderPlan(); }), h('p', { class: 'hint' }, t('consentThenBuild')));
}
function heroCard(a, said) {
  const st = heroStateOf(a.id);
  if (['unknown', 'checking', 'off'].includes(st.status) || (!st.question && !heroOwner)) return null;
  if (!st.question) return heroUnread(a.id, st);
  // the question opens when the owner asks for the character (or changes the answer), or when a build waits for it: a picture of a product in a website is not asked about by itself
  if (st.status !== 'rejected' && !st.choice && !st.asking) return h('section', { class: 'heroCard', 'aria-label': t('heroTitle') }, h('strong', {}, t('heroTitle')),
    h('button', { type: 'button', class: 'secondary', onclick: () => { st.asking = true; renderChat(); } }, t('heroAsk')));
  if (st.status !== 'rejected' && st.asking) return h('section', { class: 'heroCard', 'aria-label': t('heroTitle') }, photoQuestion(a.id, st, () => { if (!st.error) st.asking = false; renderChat(); if (S.photoWaiting) renderPlan(); }));
  const kids = [h('strong', {}, t('heroTitle'))];
  if (st.status !== 'rejected') kids.push(h('p', { class: 'hint' }, `${t('consentYours')} ${(st.question.text[S.lang] || st.question.text.en).choices[st.choice]}. `,
    st.final ? null : h('button', { type: 'button', class: 'secondary consentChange', onclick: () => { st.asking = true; st.ticked = false; renderChat(); } }, t('consentChange'))));
  if (st.stopped) kids.push(h('p', { role: 'alert', class: 'hint' }, t(st.stopped === 'not_stopped' ? 'consentNotStopped' : 'consentStopped')));
  if (st.choice === 'none' && st.status !== 'rejected') {
    kids.push(h('p', { role: 'status' }, t('consentNone')));
    return h('section', { class: 'heroCard', 'aria-label': t('heroTitle') }, kids);
  }
  const run = async () => {
    st.status = 'working'; st.error = null; renderChat();
    try { st.data = await api(`/api/v28/projects/${pid()}/game-hero-preview`, { method: 'POST', body: { attachment_id: a.id, description: String(said || '').slice(0, 2000) } }); st.status = 'shown'; }
    catch (e) { st.status = 'failed'; st.error = explain(e); }
    renderChat();
  };
  if (st.status === 'idle') kids.push(h('button', { type: 'button', class: 'secondary', onclick: run }, t('heroAsk')));
  if (st.status === 'working') kids.push(h('p', { role: 'status', class: 'hint' }, t('heroWorking')));
  if (st.status === 'failed') kids.push(h('p', { role: 'alert', class: 'hint', dir: 'auto' }, `${t('heroFail')} ${st.error}`), h('button', { type: 'button', class: 'secondary', onclick: run }, t('tryAgain')));
  if (['shown', 'approved', 'rejected'].includes(st.status) && st.data) {
    kids.push(h('img', { class: 'heroPreview', alt: t('heroAlt'), width: 192, src: `data:image/png;base64,${st.data.image_base64}`, onload: keyOutGreen }));
    kids.push(h('p', { class: 'hint' }, st.data.reused ? t('heroReused') : `${t('heroCost')}: ${st.data.quote_usd} USD`));
    if (st.data.note) kids.push(h('p', { class: 'hint heroNote', dir: 'auto' }, st.data.note));
  }
  if (st.status === 'shown') kids.push(h('div', { class: 'actions' },
    h('button', { type: 'button', onclick: async () => {
      try { await api(`/api/v28/projects/${pid()}/game-hero-preview/approve`, { method: 'POST', body: { photo_sha256: st.data.photo_sha256, hero_sha256: st.data.hero_sha256 } }); st.status = 'approved'; }
      catch (e) { st.status = 'failed'; st.error = explain(e); }
      renderChat();
    } }, t('heroApprove')),
    h('button', { type: 'button', class: 'secondary', onclick: async () => {
      try { await api(`/api/v28/projects/${pid()}/game-hero-preview/reject`, { method: 'POST', body: { photo_sha256: st.data.photo_sha256 } }).then(r => { st.stopped = (r && r.build) || null; }); st.status = 'rejected'; }
      catch (e) { st.status = 'failed'; st.error = explain(e); }
      renderChat();
    } }, t('heroReject'))));
  if (st.status === 'approved') kids.push(h('p', { role: 'status' }, t('heroApproved')));
  if (st.status === 'rejected') kids.push(h('p', { role: 'status', class: 'hint' }, t('heroRejected')));
  return h('section', { class: 'heroCard', 'aria-label': t('heroTitle') }, kids);
}

function sketchCard(a, current) {
  const st = sketchState(a.direction_fp);
  const v = st.view;
  const kids = [h('header', { class: 'sketchBar' }, h('strong', {}, t('sketchTitle')), h('span', { class: 'pill warn' }, t('sketchDraft')))];
  if (!current) {                                                // an earlier direction: its line, no frame
    kids.push(h('p', { class: 'sketchOld hint' }, t('sketchOld')));
    return h('section', { class: 'sketchCard old', 'aria-label': t('sketchTitle') }, kids);
  }
  const nodes = { devices: {} };
  st.nodes = nodes;
  if (st.id && v) {
    nodes.frame = h('iframe', { class: `sketchFrame ${st.device}`, title: t('sketchFrameTitle'), sandbox: '',
      src: `/api/v28/projects/${pid()}/sketches/${encodeURIComponent(st.id)}/page?v=${st.frameKey}`, 'data-key': String(st.frameKey) });
    kids.push(deviceSwitch(st, nodes, () => updateSketchDom(st)));
    kids.push(h('div', { class: 'sketchFrameWrap' }, nodes.frame));
    kids.push(h('dl', { class: 'sketchRows' }, sketchSummaryRows(v).map(([k, val]) => h('div', {}, h('dt', {}, k), h('dd', { dir: 'auto' }, val)))));
  }
  nodes.state = h('p', { class: 'sketchState', role: 'status', dir: 'auto' }, st.error ? t('sketchError') : st.id ? sketchWordsLine(st) : t('sketchLoading'));
  kids.push(nodes.state);
  if (st.id && v) {                                              // new words, for the price it names (hidden while they are free)
    nodes.pay = h('button', { type: 'button', class: 'secondary sketchPay', hidden: true, onclick: () => payForSketchWords(st, a) }, '');
    nodes.payError = h('p', { class: 'sketchPayError hint', role: 'alert', dir: 'auto', hidden: true }, '');
    kids.push(nodes.pay, nodes.payError);
    updateSketchDom(st);
  }
  if (st.error) kids.push(h('button', { type: 'button', class: 'secondary', onclick: () => { st.error = null; ensureSketch(a); renderChat(); } }, t('tryAgain')));
  kids.push(h('p', { class: 'sketchNote hint', dir: 'auto' }, t('sketchNote')));
  return h('section', { class: 'sketchCard', 'aria-label': t('sketchTitle') }, kids);
}

/* ---------- the build card (warehouse 124): the sketch card's component, fed by a real build ---------- */
// ONE card component: the frame, the phone / desktop switch and the bar are the direction sketch's (deviceSwitch below,
// the same CSS classes). Here it shows the customer's real build, with its build id on it; the customer takes a screenshot
// of it with their own device and uploads it to this conversation. The window width the frame has at that moment is stored
// with the image and told to the model; the image is a pointer to the component that is wrong, never a brief.
const SHOT_MAX_BYTES = 3 * 1024 * 1024, SHOT_MAX_SIDE = 2000;
function deviceSwitch(st, nodes, onChange) {
  const dev = (device, label) => (nodes.devices[device] = h('button', { type: 'button', class: 'secondary', 'aria-pressed': String(st.device === device),
    onclick: () => { st.device = device; onChange(); } }, label));
  return h('div', { class: 'sketchTools', role: 'group', 'aria-label': t('previewDevice') },
    dev('phone', t('devPhone')), dev('desktop', t('devDesktop')));
}
function buildCardState() {
  return S.buildCard || (S.buildCard = { device: 'phone', nodes: null, busy: false, error: '' });
}
function frameWidth(frame) { return Math.round(frame.getBoundingClientRect().width); }
function updateBuildCardDom(st) {
  const n = st.nodes;
  if (!n) return;
  if (n.frame) n.frame.className = `sketchFrame ${st.device}`;
  for (const [dev, btn] of Object.entries(n.devices || {})) btn.setAttribute('aria-pressed', String(dev === st.device));
  if (n.width && n.frame) n.width.textContent = t('shotWidth')(frameWidth(n.frame));
  if (n.state) n.state.textContent = st.busy ? t('shotSending') : '';
  if (n.error) { n.error.textContent = st.error || ''; n.error.hidden = !st.error; }
  if (n.upload) n.upload.disabled = st.busy;
}
function buildCardKey() {
  const b = S.build, p = S.preview;
  const acc = p && S.previewAccess && S.previewAccess.id === p.id ? S.previewAccess.url : '';
  return b && String(b.status).toLowerCase() === 'ready' ? [b.id, p && p.id, p && p.status, acc].join('|') : '';
}
// a screenshot as base64: as it is when it is within the limit, otherwise brought down in the browser (2000 px, JPEG), as the
// image attachments are (visual-edit.js)
async function shotBase64(file) {
  let blob = file;
  if (file.size > SHOT_MAX_BYTES) {
    const bmp = await createImageBitmap(file);
    const scale = Math.min(1, SHOT_MAX_SIDE / Math.max(bmp.width, bmp.height));
    const c = document.createElement('canvas');
    c.width = Math.max(1, Math.round(bmp.width * scale)); c.height = Math.max(1, Math.round(bmp.height * scale));
    c.getContext('2d').drawImage(bmp, 0, 0, c.width, c.height);
    blob = await new Promise(r => c.toBlob(r, 'image/jpeg', 0.85));
  }
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).split(',', 2)[1]); r.onerror = reject; r.readAsDataURL(blob);
  });
}
const shotPath = () => `/api/v28/projects/${pid()}/builds/${encodeURIComponent(S.build.id)}/shots`;
async function uploadShot(file) {
  const st = buildCardState();
  if (!file || st.busy || !S.build || !st.nodes || !st.nodes.frame) return;
  st.error = '';
  if (!/^image\/(png|jpeg|webp)$/.test(file.type)) { st.error = t('shotBadFile'); updateBuildCardDom(st); return; }
  st.busy = true; updateBuildCardDom(st);
  try {
    const width = Math.min(3840, Math.max(240, frameWidth(st.nodes.frame)));    // read now: what the customer is looking at
    const data = await shotBase64(file);
    // I2: the screenshot is of the version the frame is showing (the preview's own), not the build's first version
    const shown = (S.preview && S.preview.version_id) || currentVersionId();
    await sendChat({ data_base64: data, viewport_width: width, ...(shown ? { version_id: shown } : {}) }, t('shotSent'), shotPath);
  } catch (e) { st.error = explain(e); }
  finally { st.busy = false; updateBuildCardDom(st); }
}
function buildCard() {
  const key = buildCardKey();
  S.buildCardKey = key;
  if (!key) return null;
  const b = S.build, p = S.preview, st = buildCardState();
  const nodes = { devices: {} };
  st.nodes = nodes;
  const kids = [h('header', { class: 'sketchBar' }, h('strong', {}, t('buildCardTitle')),
    h('span', { class: 'pill' }, `${t('buildCardId')}: `, h('code', { dir: 'ltr', class: 'buildId' }, String(b.id))))];
  const running = p && p.status === 'RUNNING' && p.preview_url;
  const acc = running && S.previewAccess && S.previewAccess.id === p.id ? S.previewAccess : null;
  if (running && !acc) requestPreviewAccess(p);
  if (acc) {
    nodes.frame = h('iframe', { class: `sketchFrame ${st.device}`, title: t('buildFrameTitle'), src: acc.url,
      sandbox: 'allow-scripts allow-forms allow-same-origin allow-popups', referrerpolicy: 'no-referrer' });
    kids.push(deviceSwitch(st, nodes, () => updateBuildCardDom(st)), h('div', { class: 'sketchFrameWrap' }, nodes.frame));
    nodes.upload = h('input', { type: 'file', id: 'shotFile', accept: 'image/png,image/jpeg,image/webp',
      onchange: ev => { const f = ev.target.files && ev.target.files[0]; ev.target.value = ''; uploadShot(f); } });
    nodes.width = h('p', { class: 'hint shotWidth', dir: 'auto' }, '');
    nodes.state = h('p', { class: 'sketchState', role: 'status', dir: 'auto' }, '');
    nodes.error = h('p', { class: 'sketchPayError hint', role: 'alert', dir: 'auto', hidden: true }, '');
    kids.push(h('div', { class: 'shotRow' }, h('label', { for: 'shotFile' }, t('shotUploadLabel')), nodes.upload, nodes.width),
      nodes.state, nodes.error, h('p', { class: 'sketchNote hint', dir: 'auto' }, t('shotNote')));
  } else {
    kids.push(h('p', { class: 'sketchState', role: 'status', dir: 'auto' }, running ? t('previewStarting') : t('noPreview')));
    if (!running && currentVersionId()) kids.push(h('button', { type: 'button', class: 'secondary', onclick: () => startPreview(currentVersionId()) }, t('startPreview')));
  }
  const card = h('section', { class: 'sketchCard buildCard', 'aria-label': t('buildCardTitle') }, kids);
  setTimeout(() => updateBuildCardDom(st), 0);          // the width is read once the frame has its place
  return card;
}
/* The owner, 2026-11-29 (greeting by name; the words changed on 2026-11-30, see welcomeBubble). The name is the account's own display name (S.me.display_name, first word
   only); an account without one is greeted without a name -- none is guessed from the e-mail address. */
function firstName() {
  const full = typeof S.me?.display_name === 'string' ? S.me.display_name.trim() : '';
  return full ? full.split(/\s+/)[0] : '';
}
/* The owner, 2026-11-30: the welcome is the chat's own first message, in an assistant bubble: "שלום שי! מה בונים היום?",
   one sentence on what can be built, and the suggestions as chips. What can be built is NOT written here: it is what the
   server says this account may have (GET /api/v28/me: output_types = output_profile.executable_for, page_types = the
   website profile's), so a game is offered only to an account the games rollout admits, and a type the registry does not
   support is never offered. An account the server says nothing about is offered nothing (no guess). */
function welcomeChips() {
  if (!S.me || !Array.isArray(S.me.output_types)) return [];
  const outputs = new Set(S.me.output_types);
  const pages = new Set(Array.isArray(S.me.page_types) ? S.me.page_types : []);
  const open = {
    business: () => outputs.has('website') && pages.has('business'),
    landing: () => outputs.has('website') && pages.has('landing'),
    game: () => outputs.has('game'),
    app: () => outputs.has('web_app'),
  };
  return t('welcomeChips').filter(c => open[c.id] && open[c.id]());
}
function listOf(items) {
  try { return new Intl.ListFormat(locale(), { style: 'long', type: 'conjunction' }).format(items); }
  catch { return items.join(', '); }
}
function welcomeBubble(chips) {
  if (S.projectId || !S.me) return null;                     // the greeting belongs to the new conversation, not to a project
  const kids = [h('span', { class: 'sr' }, `${t('assistant')}: `),
    h('p', { class: 'welcomeHi', dir: 'auto' }, t('welcomeHello')(firstName()))];
  if (chips.length) kids.push(h('p', { class: 'welcomeCan', dir: 'auto' }, t('welcomeCan')(listOf(chips.map(c => c.label)))));
  return h('div', { class: 'bubble assistant welcomeBubble', dir: 'auto' }, kids);
}
// Landing on the welcome no longer opens the last project, so a build still running is offered here, as a link.
function welcomeRunningBuild() {
  if (S.projectId) return null;
  const running = S.projects.filter(p => projectStatus(p) === 'building')
    .sort((a, b) => String(b.updated_at || b.created_at || '').localeCompare(String(a.updated_at || a.created_at || '')))[0];
  if (!running) return null;
  return h('p', { class: 'welcomeBuild', role: 'status' }, h('span', {}, `${t('welcomeBuildRunning')} · `),
    h('button', { type: 'button', class: 'linkBtn', 'data-project': running.id, onclick: () => selectProject(running.id) }, t('welcomeBuildOpen')(running.title || t('untitled'))));
}
/* The owner, 2026-11-30 (phone): in a Hebrew bubble the "1." "2." "3." of a list did not start at the right edge, wrapped
   items ran into each other and brackets and dashes jumped. One bidi paragraph for the whole message cannot be right for
   every line, so each line is its own block with dir="auto" (the direction of the line's own first letter), and a numbered
   item is a two-column block: the number at the start of the line (the right edge in Hebrew and Arabic), the text beside
   it, so a wrapped line stays under its own text. Blank lines stay as a gap. The text goes in as text, never as markup. */
const NUMBERED_ITEM = /^\s*(\d{1,3}[.)])\s+(.*)$/;
/* Runs that read left to right inside a right-to-left line (the owner, 2026-11-30, phone: "03-" ended one line and
   "5551234" began the next). A phone number, a time range ("12:00-23:00") and a price ("16 ₪", "$5") are each wrapped in
   <bdi dir="ltr"> that does not break, so the run keeps its order and stays on one line. */
// Each number is bounded ({0,15}): an unbounded run of digits made the pattern quadratic (a 20000-digit message took a second).
const LTR_RUN = /(?:\+\d{1,3}[-\s])?0?\d{1,2}[-\s]?\d{3}[-\s]?\d{4}(?!\w)|\d{1,2}:\d{2}(?:\s?[-–]\s?\d{1,2}:\d{2})?|\d[\d,.]{0,15}(?:\s?[-–]\s?\d[\d,.]{0,15})?\s?(?:₪|ש"ח|\$|€)|(?:₪|\$|€)\s?\d[\d,.]{0,15}(?:\s?[-–]\s?\d[\d,.]{0,15})?/g;
function withLtrRuns(line) {
  const out = []; let at = 0;
  for (const m of line.matchAll(LTR_RUN)) {
    if (/[\w.]/.test(line[m.index - 1] || '')) continue;      // the middle of a longer word or number is not a run (no lookbehind: old iPhones refuse the whole script)
    if (m.index > at) out.push(line.slice(at, m.index));
    out.push(h('bdi', { dir: 'ltr', class: 'ltrRun' }, m[0]));
    at = m.index + m[0].length;
  }
  if (at < line.length) out.push(line.slice(at));
  return out;
}
function messageBody(text) {
  const lines = String(text ?? '').split(/\r?\n/);
  return h('div', { class: 'msgBody' }, lines.map(line => {
    if (!line.trim()) return h('div', { class: 'msgGap', 'aria-hidden': 'true' });
    const item = NUMBERED_ITEM.exec(line);
    if (item) return h('p', { class: 'msgLine msgItem', dir: 'auto' }, h('span', { class: 'msgNum' }, item[1]), h('span', { class: 'msgTxt' }, withLtrRuns(item[2])));
    return h('p', { class: 'msgLine', dir: 'auto' }, withLtrRuns(line));
  }));
}
/* ---------- photos and logo, chosen in the chat (the owner, 2026-11-30) ----------
   Two cards under the conversation, each a native form: a fieldset of radio inputs (arrow keys, space, focus ring and the
   screen reader's "n of 9" come from the browser), a button that is disabled until something is chosen, and a button that
   skips. Nothing is chosen for the customer and nothing is paid by looking: the search and the three sketches start on
   their own button. The server's words and numbers are shown as the server sent them (omni_prod/photo_picker.py,
   omni_prod/logo_picker.py); this code only draws them and sends the customer's taps. */
const pickState = (kind, key = '') => {
  S.pick = S.pick || {};
  const id = `${kind}:${key}`;
  return (S.pick[id] = S.pick[id] || { selected: null, msg: '', busy: false, draft: '' });
};
// A tap changes the brief: a new revision. The new view replaces the old, the plan is asked again, nothing else moves.
function adoptDiscovery(view) {
  S.disc = view; S.plan = null;
  renderChat(); renderDiscovery(); renderTabs();
  if (S.disc.complete && !S.updatingAnswers) requestBriefPlan(false);
}
async function pickCall(st, path, body, { then, busy } = {}) {
  if (st.busy) return;
  const project = S.projectId;
  st.busy = busy || true; st.msg = ''; renderChat();
  try {
    const out = await api(path, { method: 'POST', body: { revision: S.disc.brief.revision, request_key: newKey(), ...body } });
    if (!stillOn(project)) return;
    st.busy = false;
    await then(out);
  } catch (e) {
    if (!stillOn(project)) return;
    st.busy = false; st.msg = explain(e); renderChat();
    if (e instanceof ApiError && e.status === 409) restoreConversation();     // another tab moved the brief: read it again
  }
}
// In the grid the two links are not tab stops (tabindex -1; a mouse or a finger still follows them): nine photos would put
// eighteen of them between the radio group and the button that uses the chosen one. Once chosen, the credit is in the tab order.
const creditLine = (c, inGrid = false) => h('span', { class: 'photoCredit', lang: 'en', dir: 'ltr' }, 'Photo by ',
  h('a', { href: c.photographer_url, target: '_blank', rel: 'noopener noreferrer', tabindex: inGrid ? '-1' : null }, c.photographer), ' on ',
  h('a', { href: 'https://unsplash.com/?utm_source=148ai&utm_medium=referral', target: '_blank', rel: 'noopener noreferrer', tabindex: inGrid ? '-1' : null }, 'Unsplash'));

/* -- photos -- */
async function photoSearch(place) {
  const st = pickState('photo', place);
  if (st.busy) return;
  const project = S.projectId;
  st.busy = 'search'; st.msg = ''; st.fk = `photo-${place}-search`; renderChat();
  try {
    const out = await api(`/api/v28/projects/${pid()}/photos/search`, { method: 'POST', body: { place, ...(st.draft.trim() ? { query: st.draft.trim() } : {}) } });
    if (!stillOn(project)) return;
    st.busy = false; st.candidates = out.candidates || []; st.selected = null;
    st.msg = st.candidates.length ? '' : t('pkNone');
    st.fk = st.candidates.length ? `photo-${place}-0` : `photo-${place}-search`;
  } catch (e) {
    if (!stillOn(project)) return;
    st.busy = false; st.msg = explain(e); st.fk = `photo-${place}-search`;
  }
  renderChat();
}
function photoDone(place) {
  const st = pickState('photo', place);
  return out => { st.candidates = null; st.selected = null; st.open = false; st.fk = `photo-${place}-change`; adoptDiscovery(out); };
}
function photoSlot(slot, configured) {
  const place = slot.place, st = pickState('photo', place);
  const title = h('h4', { id: `photoSlot-${place}` }, slot.label);
  if (slot.state !== 'pending' && !st.open) {
    const line = slot.state === 'chosen'
      ? [h('img', { class: 'photoDone', src: slot.photo.src.replace(/w=\d+/, 'w=240'), alt: slot.photo.alt, width: 96, height: 72 }),
         h('div', {}, h('p', { class: 'hint' }, t('pkPhotoChosen')), creditLine(slot.photo))]
      : [h('p', { class: 'hint' }, t('pkPhotoGenerate'))];
    return h('div', { class: 'pickSlot', role: 'group', 'aria-labelledby': `photoSlot-${place}` }, title,
      h('div', { class: 'pickDone' }, line),
      configured ? h('button', { type: 'button', class: 'secondary', 'data-fk': `photo-${place}-change`,
        onclick: () => { st.open = true; st.fk = `photo-${place}-search`; renderChat(); } }, t('pkPhotoChange')) : null);
  }
  if (!configured) return null;
  const busy = st.busy === 'search';
  const cands = st.candidates || [];
  const search = h('div', { class: 'pickSearch' },
    h('label', { for: `photoQ-${place}` }, h('span', {}, t('pkSearchLabel'))),
    h('div', { class: 'row' },
      h('input', { id: `photoQ-${place}`, type: 'text', maxlength: 100, value: st.draft, 'data-fk': `photo-${place}-search`, dir: 'auto',
        oninput: e => { st.draft = e.target.value; },
        onkeydown: e => { if (e.key === 'Enter') { e.preventDefault(); photoSearch(place); } } }),
      h('button', { type: 'button', class: 'secondary', disabled: busy || st.busy ? true : null, onclick: () => photoSearch(place) },
        cands.length ? t('pkSearchAgain') : t('pkSearchBtn'))));
  const grid = cands.length ? h('fieldset', { class: 'pickGrid photoGrid', disabled: st.busy ? true : null },
    h('legend', {}, t('pkPhotoLegend')),
    cands.map((c, i) => h('figure', { class: 'pickOpt photoOpt' },
      h('label', {}, h('input', { type: 'radio', name: `photo_${place}`, value: c.id, checked: st.selected === c.id ? true : null,
        'data-fk': `photo-${place}-${i}`,
        onchange: () => { st.selected = c.id; const b = document.getElementById(`photoUse-${place}`); if (b) b.disabled = false; } }),
        h('img', { src: c.thumb, alt: c.alt || `${c.photographer}`, loading: 'lazy', decoding: 'async', width: 200, height: 150 })),
      h('figcaption', {}, creditLine(c, true))))) : null;
  const actions = h('div', { class: 'row pickActions' },
    cands.length ? h('button', { type: 'button', id: `photoUse-${place}`, disabled: st.selected && !st.busy ? null : true,
      onclick: () => pickCall(st, `/api/v28/projects/${pid()}/photos/choice`, { place, photo_id: st.selected }, { then: photoDone(place), busy: 'choose' }) }, t('pkPhotoUse')) : null,
    h('button', { type: 'button', class: 'ghost', disabled: st.busy ? true : null,
      onclick: () => pickCall(st, `/api/v28/projects/${pid()}/photos/choice`, { place, generate: true }, { then: photoDone(place), busy: 'choose' }) }, t('pkPhotoSkip')));
  return h('div', { class: 'pickSlot', role: 'group', 'aria-labelledby': `photoSlot-${place}` }, title, search, grid, actions,
    h('p', { class: `msg${st.busy ? ' ok' : ''}`, role: 'status' }, st.busy === 'search' ? t('pkSearching') : st.msg));
}
function photoCard() {
  const ph = S.disc && S.disc.photos;
  if (!ph || !ph.slots || !ph.slots.length) return null;
  const slots = ph.slots.map(s => photoSlot(s, ph.configured)).filter(Boolean);
  if (!slots.length) return null;
  return h('section', { class: 'bubble assistant pickCard', 'aria-labelledby': 'photoCardTitle' },
    h('span', { class: 'sr' }, `${t('assistant')}: `), h('h3', { id: 'photoCardTitle' }, t('pkPhotosTitle')),
    h('p', { class: 'hint' }, t('pkPhotosIntro')), slots);
}

/* -- logo -- */
const svgSrc = svg => 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
// One automatic load per state of the card (2026-12-20): a failed GET used to be asked again on every render, a request
// every few milliseconds for as long as the page stayed open. After a failure the card says why and offers "try again".
const logoLoadKey = lg => `${lg.state}:${(lg.chosen && lg.chosen.sketch_id) || ''}`;
async function logoLoad() {
  const st = pickState('logo');
  if (st.loading || st.grid) return;
  const project = S.projectId;
  st.loading = true;
  st.failedFor = null;
  try {
    const out = await api(`/api/v28/projects/${pid()}/logo`);
    if (!stillOn(project)) return;
    st.grid = out; st.svg = out.logo_svg || st.svg;
    st.msg = '';                                  // a read that worked after "try again" leaves no failure line behind
  } catch (e) {
    if (!stillOn(project)) return;
    st.msg = explain(e);
    st.failedFor = S.disc && S.disc.logo ? logoLoadKey(S.disc.logo) : '';
  }
  st.loading = false;
  renderChat();
}
function logoDirection(d) { return t(`pkDir_${d}`); }
function logoCard() {
  const lg = S.disc && S.disc.logo;
  if (!lg || !['needs_name', 'available', 'offered', 'chosen', 'declined'].includes(lg.state)) return null;
  if (lg.state === 'available' && !lg.configured) return null;        // not offered where it cannot be made: no empty promise
  if (lg.state === 'needs_name' && !lg.configured) return null;
  const st = pickState('logo');
  const path = tail => `/api/v28/projects/${pid()}/logo/${tail}`;
  const kids = [h('span', { class: 'sr' }, `${t('assistant')}: `), h('h3', { id: 'logoCardTitle' }, t('pkLogoTitle'))];
  const status = h('p', { class: `msg${st.busy ? ' ok' : ''}`, role: 'status' },
    st.busy === 'offer' ? t('pkLogoMaking') : st.busy === 'revise' ? t('pkLogoMakingOne') : st.busy === 'choose' ? t('pkLogoFinishing') : st.msg);
  const decline = label => h('button', { type: 'button', class: 'ghost', 'data-fk': 'logo-decline', disabled: st.busy ? true : null,
    onclick: () => pickCall(st, path('choice'), { decline: true }, { busy: 'choose', then: out => { st.grid = null; st.svg = null; st.fk = 'logo-reopen'; adoptDiscovery(out.view); } }) }, label);
  if (lg.state === 'needs_name') {
    // 2026-12-30: the card used to be hidden without a word when the request named no business, so the sketches were never
    // offered. The name is sent as the customer's own message ("שם העסק: X"), which the brief keeps as his fact.
    const send = () => { const name = st.draft.trim(); if (!name) { st.msg = t('pkLogoNameEmpty'); st.fk = 'logo-name'; renderChat(); return; }
      // a name with punctuation is sent in quotes, so that it is read whole
      const whole = !/[.,:–—]/.test(name) ? name : name.includes('"') ? `“${name}”` : `"${name}"`;
      st.draft = ''; st.msg = ''; sendChat({ message: `${S.lang === 'en' ? 'business name' : 'שם העסק'}: ${whole}` }, name); };
    kids.push(h('p', { class: 'hint' }, t('pkLogoNeedsName')),
      h('div', { class: 'pickSearch' }, h('label', { for: 'logoNameText' }, h('span', {}, t('pkLogoNameLabel'))),
        h('div', { class: 'row' },
          h('input', { id: 'logoNameText', type: 'text', maxlength: 40, value: st.draft, dir: 'auto', 'data-fk': 'logo-name',
            oninput: e => { st.draft = e.target.value; }, onkeydown: e => { if (e.key === 'Enter') { e.preventDefault(); send(); } } }),
          h('button', { type: 'button', class: 'secondary', 'data-fk': 'logo-name-send', onclick: send }, t('pkLogoNameSend')))), status);
  } else if (lg.state === 'available') {
    kids.push(h('p', { class: 'hint' }, t('pkLogoIntro')),
      h('div', { class: 'row pickActions' },
        h('button', { type: 'button', 'data-fk': 'logo-offer', disabled: st.busy ? true : null,
          onclick: () => pickCall(st, path('offer'), {}, { busy: 'offer', then: out => { st.grid = null; st.selected = null; st.fk = 'logo-grid'; adoptDiscovery(out.view); } }) }, t('pkLogoOffer')),
        decline(t('pkLogoDecline'))), status);
  } else if (lg.state === 'declined') {
    kids.push(h('p', { class: 'hint' }, t('pkLogoDeclined')),
      lg.configured ? h('button', { type: 'button', class: 'secondary', 'data-fk': 'logo-reopen', disabled: st.busy ? true : null,
        onclick: () => pickCall(st, path('offer'), {}, { busy: 'offer', then: out => { st.grid = null; st.fk = 'logo-grid'; adoptDiscovery(out.view); } }) }, t('pkLogoReopen')) : null, status);
  } else {
    const failed = !st.grid && st.failedFor != null && st.failedFor === logoLoadKey(lg);
    if (!st.grid && !st.loading && !failed) logoLoad();
    const g = st.grid;
    const chosen = lg.state === 'chosen' ? lg.chosen : null;
    if (chosen && st.svg) {
      kids.push(h('div', { class: 'pickDone logoDone' },
        h('img', { class: 'logoChosen', src: svgSrc(st.svg), alt: `${t('pkLogoChosenAlt')}: ${lg.name || ''}` }),
        h('div', {}, h('p', { class: 'hint' }, t('pkLogoChosen')),
          chosen.reconfirm ? h('p', { class: 'msg', role: 'note' }, t('pkLogoReconfirm')) : null,
          h('button', { type: 'button', class: 'secondary', 'data-fk': 'logo-another', disabled: st.busy ? true : null,
            onclick: () => { st.again = !st.again; st.fk = 'logo-another'; renderChat(); } }, st.again ? t('pkLogoKeep') : t('pkLogoAnother')))));
    }
    if (!g && failed) kids.push(                                   // the reason is in the card's status line (st.msg)
      h('button', { type: 'button', class: 'secondary', 'data-fk': 'logo-retry', onclick: () => { st.failedFor = null; st.fk = 'logo-retry'; logoLoad(); } }, t('tryAgain')));
    else if (!g) kids.push(h('p', { class: 'hint', role: 'status' }, t('pkLogoLoading')));
    if (g && (lg.state === 'offered' || st.again)) {
      const left = g.remaining ? g.remaining.revisions : 0;
      kids.push(
        h('fieldset', { class: 'pickGrid logoGrid', disabled: st.busy ? true : null },
          h('legend', {}, t('pkLogoLegend')),
          g.options.map((o, i) => h('div', { class: 'pickOpt logoOpt' },
            h('label', {}, h('input', { type: 'radio', name: 'logo_pick', value: o.id, checked: st.selected === o.id ? true : null,
              'data-fk': `logo-opt-${i}`,
              onchange: () => { st.selected = o.id; for (const id of ['logoUse', 'logoChange']) { const b = document.getElementById(id); if (b) b.disabled = false; } } }),
              h('img', { src: svgSrc(o.svg), alt: t('pkOptionAlt')(logoDirection(o.direction), o.font, i + 1, g.options.length) }),
              h('span', { class: 'pickLabel' }, logoDirection(o.direction)))))),
        h('div', { class: 'row pickActions' },
          h('button', { type: 'button', id: 'logoUse', disabled: st.selected && !st.busy ? null : true,
            onclick: () => pickCall(st, path('choice'), { option: st.selected }, { busy: 'choose', then: out => { st.svg = out.logo_svg; st.again = false; st.grid = null; st.fk = 'logo-another'; adoptDiscovery(out.view); } }) }, t('pkLogoUse')),
          decline(t('pkLogoDecline'))),
        lg.state === 'offered' ? h('div', { class: 'pickSearch' },
          h('label', { for: 'logoChangeText' }, h('span', {}, t('pkLogoChangeLabel'))),
          h('div', { class: 'row' },
            h('input', { id: 'logoChangeText', type: 'text', maxlength: 120, value: st.draft, dir: 'auto', 'data-fk': 'logo-change-text',
              disabled: left < 1 ? true : null, oninput: e => { st.draft = e.target.value; } }),
            h('button', { type: 'button', class: 'secondary', id: 'logoChange', disabled: st.selected && left > 0 && !st.busy ? null : true,
              onclick: () => { const change = st.draft.trim(); if (!change) { st.msg = t('pkLogoChangeEmpty'); st.fk = 'logo-change-text'; renderChat(); return; }
                pickCall(st, path('revise'), { option: st.selected, change }, { busy: 'revise', then: out => { st.grid = null; st.selected = null; st.draft = ''; st.fk = 'logo-grid'; adoptDiscovery(out.view); } }); } }, t('pkLogoChangeBtn'))),
          h('p', { class: 'hint' }, left < 1 ? t('pkLogoNoMore') : t('pkLogoLeft')(left))) : null);
    }
    kids.push(status);
  }
  return h('section', { class: 'bubble assistant pickCard logoCard', 'aria-labelledby': 'logoCardTitle' }, kids);
}
// The card is rebuilt with the conversation; where the customer was (an element carrying data-fk) is found again.
function pickFocusKey() {
  const a = document.activeElement;
  const el = a && a.closest ? a.closest('.pickCard') && a : null;
  return el && el.dataset ? el.dataset.fk || null : null;
}
function pickRestoreFocus(box, key) {
  const want = (S.pick && Object.values(S.pick).map(s => s && s.fk).find(Boolean)) || key;
  if (S.pick) for (const s of Object.values(S.pick)) if (s && s.fk) s.fk = null;
  if (!want) return;
  const el = box.querySelector(`[data-fk="${want}"]`) || (want.endsWith('-grid') ? box.querySelector('.pickGrid input, .pickGrid') : null);
  if (el && el.focus) el.focus({ preventScroll: false });
}
// A failure message belongs to the build its action names; once the project's current build is a different one that is
// ready, the failure is history: no retry or edit button, one line saying so. The stored message is never changed.
function failureSuperseded(m, build) {
  const kinds = ['retry_build', 'edit_requirements'];
  if (!m || m.role !== 'assistant' || m.intent !== 'build_failed') return false;
  const own = (m.actions || []).find(a => kinds.includes(a.type) && a.build_id);
  return Boolean(own && build && build.id && String(build.status).toLowerCase() === 'ready' && build.id !== own.build_id);
}
function ledChat() { return Boolean(S.chat && (S.chat.messages || []).some(m => m && m.led)); }   // the owner's led conversation: the model is the conversation, no mode line
function renderChat() {
  const box = $('thread'); if (!box) return;
  renderChatStatus();                                     // the line belongs to one project: another project's screen does not show it
  const msgs = (S.projectId && S.chat && S.chat.messages) || [];   // a new conversation (no project yet) opens on the welcome
  const kids = [];
  if (S.projectId && S.chat && S.chat.history && S.chat.history.has_older && S.chat.history.before != null)
    kids.push(h('button', { type: 'button', class: 'secondary loadEarlier', id: 'loadEarlier', disabled: olderBusy, onclick: loadEarlier },
      olderBusy ? t('loadingEarlier') : t('loadEarlier')));
  if(S.chat && S.chat.interpreter && !ledChat()) kids.push(h('p',{class:'chatMode hint'},      // the owner's led conversation (a message with `led`) shows no mode label
    S.chat.interpreter==='model-via-worker'?t('aiMode'):t('guidedMode')));
  const welcome = !msgs.length;
  $('chatForm').classList.toggle('composerHero', welcome);   // the empty conversation: the input is the main thing on the screen
  if (welcome) {
    const chips = welcomeChips();
    kids.push(h('div', { class: 'welcomeChat' }, welcomeBubble(chips),
      welcomeRunningBuild(),
      S.chat && S.chat.unavailable ? h('p', { class: 'msg' }, S.chat.unavailable) : null,
      S.chat && S.chat.retry ? h('button', { type: 'button', class: 'secondary', onclick: restoreConversation }, t('tryAgain')) : null,
      chips.length ? h('div', { class: 'welcomeChips', role: 'group', 'aria-label': t('welcomeChipsLabel') }, chips.map(c =>
        h('button', { type: 'button', class: 'secondary chip', 'data-chip': c.id, onclick: () => {
          $('chatInput').value = c.prompt; autoGrow(); $('chatInput').focus();
          voiceReplaced();
        } }, c.label))) : null));
  }
  else if (S.chat && S.chat.unavailable) kids.push(h('p', { class: 'msg' }, S.chat.unavailable));
  const lastAssistant = msgs.map(m => m.role).lastIndexOf('assistant');
  // the actions a message carries; the last assistant message also carries the turn's own, as its buttons do
  const actionsOf = (m, i) => (i === lastAssistant && !(m.actions && m.actions.length) ? ((S.chat.turn && S.chat.turn.actions) || []) : (m.actions || []));
  const sketchFps = msgs.flatMap((m, i) => actionsOf(m, i).filter(a => a.type === 'direction_sketch').map(a => a.direction_fp));
  const currentSketch = sketchFps[sketchFps.length - 1];
  msgs.forEach((m, i) => {
    // review F3 (2026-11-22): the speaker, said to screen readers; an aria-label on a plain div is not read
    const bubble = h('div', { class: `bubble ${m.role}`, dir: 'auto' }, h('span', { class: 'sr' }, `${m.role === 'customer' ? t('you') : t('assistant')}: `), messageBody(m.content));
    // the owner's example (2026-11-23): gate 1's spec is shown as the card "זה מה שנבנה" in place of the paragraph;
    // the card carries every part of the message (omni_prod/conversation/spec_card.py), and the message stays the record
    const specAct = i === lastAssistant ? (m.actions && m.actions.length ? m.actions : ((S.chat.turn && S.chat.turn.actions) || []))
      .find(a => a.type === 'approve_spec' && a.card) : null;
    if (specAct) { bubble.lastChild.replaceWith(specCard(specAct.card)); bubble.classList.add('withCard'); }
    const superseded = failureSuperseded(m, S.build);
    if (superseded) bubble.append(h('p', { class: 'hint superseded' }, t('buildSuperseded')));
    if (m.role === 'assistant' && m.ai_status === 'fallback')
      bubble.append(h('p', { class: 'hint aiFallback' }, t('aiFallback')));
    if (m.attachments && m.attachments.length) bubble.append(h('div', { class: 'thumbs' }, m.attachments.map(a =>
      h('img', { src: `/api/v28/projects/${pid()}/attachments/${encodeURIComponent(a.id)}`, alt: t('attachedImage'), loading: 'lazy', width: 72, height: 72 }))));
    if (m.role === 'customer' && m.attachments && m.attachments.length === 1) { const hc = heroCard(m.attachments[0], m.content); if (hc) bubble.append(hc); }
    for (const a of actionsOf(m, i).filter(x => x.type === 'direction_sketch')) {
      const current = a.direction_fp === currentSketch;
      bubble.append(sketchCard(a, current));
      if (current) ensureSketch(a);
    }
    if (i === lastAssistant) {
      // CEO 2026-11-08: no questionnaire. Only the buttons the server sent with this turn; never the detector's
      // pending questions as a fallback (Venice asks in words; the server sends none while she leads).
      const qs = (S.chat.turn && S.chat.turn.questions) || [];
      if (qs.length) bubble.append(quickReplies(qs, m.content));
      if (!superseded) {                                  // a failure a newer build superseded offers no retry
      const acts = actionButtons(m.actions && m.actions.length ? m.actions : ((S.chat.turn && S.chat.turn.actions) || []));
      if (acts) bubble.append(acts);
      }
    }
    kids.push(bubble);
  });
  if (S.projectId && S.disc && !(S.build && !isTerminal(S.build.status))) {   // 2026-11-30: the photo and the logo are chosen here
    const cards = [photoCard(), logoCard()].filter(Boolean);
    kids.push(...cards);
  }
  const shownBuild = buildCard();                         // warehouse 124: the real build, in the conversation
  if (shownBuild) kids.push(shownBuild);
  // Build/change state lines come from the server records (no invented progress).
  if (S.build && S.build.status) {
    const st = String(S.build.status).toLowerCase();
    const counts = (S.tasks && S.tasks.tasks || []).reduce((a, x) => { a[x.state] = (a[x.state] || 0) + 1; return a; }, {});
    const label = st === 'ready' ? t('buildReady') : st === 'failed' ? friendlyError(S.build) :
      st === 'cancelled' ? t('buildCancelled') : `${t('buildRunning')}${phaseLabel(S.build.phase) ? ` · ${phaseLabel(S.build.phase)}` : ''}`;
    kids.push(h('button', { type: 'button', class: `statusline ghost${st === 'failed' ? ' bad' : ''}`, onclick: () => openTab('build') }, label,
      counts.SUCCEEDED ? ` · ${counts.SUCCEEDED} ${t('ts_SUCCEEDED')}` : ''));
  }
  if (S.mod && S.mod.status) kids.push(h('button', { type: 'button', class: 'statusline ghost', onclick: () => openTab('change') },
    S.mod.status === 'READY_FOR_REVIEW' ? reviewWords(S.mod) : S.mod.status === 'ACCEPTED' ? t('modAccepted') : t('modQueued')));
  const atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
  const heightBefore = box.scrollHeight, topBefore = box.scrollTop;
  const pickKey = pickFocusKey();
  box.replaceChildren(...kids);
  pickRestoreFocus(box, pickKey);
  if (S.keepScroll && !olderBusy) { S.keepScroll = false; box.scrollTop = topBefore + (box.scrollHeight - heightBefore); }   // older messages open above; the reader stays where they were
  else if (atEnd || msgs.length < 3 || S.forceScroll) { box.scrollTop = box.scrollHeight; S.forceScroll = false; }
}
function renderArch() {
  const panel = $('archPanel'); const a = S.arch;
  if (!a) { panel.hidden = true; return; }
  panel.hidden = false;
  const f = a.feasibility || {};
  const byId = Object.fromEntries((a.tasks || []).map(x => [x.task_id, x]));
  const layers = (a.layers || []).map((ids, i) => h('div', { class: 'layer' }, h('b', {}, `${t('layer')} ${i + 1}`),
    ids.map(id => { const x = byId[id] || {}; return h('span', { class: `tk ${x.executable === false ? 'gap' : ''}`, title: `${x.department} · ${x.agent}` },
      `${x.department} · ${ttLabel(x.task_type || id)}${x.conditional ? ` (${t('ifNeeded')})` : ''}`); })));
  const blockedByBuildGate = Boolean(S.plan && !S.plan.can_build);
  // a plan that cannot be built lists what stops it; a finding that only carries a constraint says "you can go on", which
  // contradicts the blocked header, so it is not listed there
  const stopped = blockedByBuildGate || ['BLOCKED', 'UNSUPPORTED', 'UNKNOWN'].includes(f.outcome);
  const limits = uniqueFindings((f.findings || []).filter(x => x.outcome !== 'FEASIBLE' && !(stopped && x.outcome === 'FEASIBLE_WITH_CONSTRAINTS')));
  panel.replaceChildren(h('h2', {}, t('archTitle')),
    h('p', {}, h('b', {}, `${t('feasibility')}: `), h('span', { class: `feas ${blockedByBuildGate ? 'bad' : f.outcome === 'FEASIBLE' ? 'ok' : f.outcome === 'FEASIBLE_WITH_CONSTRAINTS' ? 'warn' : 'bad'}` }, blockedByBuildGate ? t('readinessBlocked') : (t(`f_${f.outcome}`) || f.outcome))),
    // what the platform chose about people's details is read without opening the list below (2026-12-26)
    ...limits.filter(x => x.shown).map(x => h('p', { class: 'openLimit' }, findingLabel(x))),
    limits.length ? h('details', {}, h('summary', {}, `${t('constraints')} (${limits.length})`),
      // warehouse 132: a finding's item and reason are the platform's own English; only the owner's account sees them
      h('ul', {}, limits.map(x => h('li', {}, findingLabel(x),
        ownerView() ? h('details', {}, h('summary', {}, t('techDetails')),
          `${x.item}: ${x.reason}`, x.alternative ? ` — ${x.alternative}` : '') : null)))) : '',
    h('div', { class: 'layers' }, layers),
    (S.chat && S.chat.interpreter === 'deterministic' && !ledChat()) ? h('p', { class: 'hint' }, t('interpreterNote')) : '');
}
// 2026-11-14 (Michael b2): the plan refusal names the subscription's own reason (b.detail, the closed list of
// build_readiness.PLAN_REASONS), never a generic line that contradicts it ('does not authorize variable cost').
// Michael 2026-11-14 (b3): what media the build makes, one line each, from the contract (p.media) -- never from the
// goal sentence, which is the intake model's free text and dropped the butcher's hero image.
function mediaLines(p) {
  const kinds = T[S.lang].mediaKinds || T.en.mediaKinds;
  return ((p && p.media) || []).map(m => {
    const kind = kinds[m.purpose] || kinds[m.key] || T.en.mediaKinds[m.key] || m.key;
    const line = m.subject ? `${kind}: ${m.subject}` : kind;
    return m.required ? line : `${line} (${t('mediaOptional')})`;
  });
}
// One line per blocker in the plan tab (top level so the test runs this exact function).
function blockerTitle(b, p) {
  if(b.code==='capability_not_feasible')return capabilityBlockMessage(b);
  if(b.code==='requirements_invalid')return t('requirementsInvalid');
  if (b.code.startsWith('infrastructure_')) {
    const kind = ((p.infrastructure || []).find(i => b.code.startsWith(`infrastructure_${i.kind}_`)) || {}).kind;
    return t('b_infrastructure')(kind ? t(`k_${kind}`) : b.code);
  }
  if (b.code.startsWith('image_provider_')) return t('b_image_provider');
  if (b.code === 'plan_cannot_authorize_cost') return planReason(b);
  return T[S.lang][`b_${b.code}`] || T.en[`b_${b.code}`] || t('unknownBlocker');
}
function planReason(b) {
  const reason = String((b && b.detail) || '');
  return (T[S.lang].planReasons || {})[reason] || T.en.planReasons[reason] || t('b_plan_cannot_authorize_cost');
}
function capabilityBlockMessage(detail) {
  // warehouse 132: every finding is said as the server worded it (what, why, the next action) in the customer's language
  const rows = uniqueFindings((Array.isArray(detail.findings) ? detail.findings : []).filter(x => x && typeof x === 'object')).map(findingLabel);
  return t('buildNotStarted') + (rows.length ? rows.join(' ') : `${t('findingGeneralWhat')}: ${t('findingGeneralWhy')}. ${t('findingGeneralNext')}.`);
}
// One finding of the feasibility gate as the customer reads it: what, why, and the next action, in their language. The words are
// the server's (feasibility_words.attach); a finding that arrives with none says the general sentence, never its item or reason.
function findingWords(x) {
  const w = x && x.words && (x.words[S.lang] || x.words.en);
  return w && w.what && w.why && w.next ? w : { what: t('findingGeneralWhat'), why: t('findingGeneralWhy'), next: t('findingGeneralNext') };
}
function findingLabel(x) {
  const w = findingWords(x);
  return `${w.what}: ${w.why}. ${w.next}.`;
}
// Several findings can say the same thing to a customer (each unresolved question is "a detail is still unclear"): said once.
function uniqueFindings(list) {
  const seen = new Set();
  return list.filter(x => { const said = findingLabel(x); return seen.has(said) ? false : (seen.add(said), true); });
}
const TT = {
  he: { requirements:'דרישות', plan_and_quote:'תוכנית והצעת מחיר', architecture:'ארכיטקטורה', implementation:'כתיבת הקוד',
    unit_tests:'בדיקות בסביבה מבודדת', repair:'תיקונים', preview_smoke:'הפעלת תצוגה', behavioural_acceptance:'בדיקות התנהגות',
    browser_flow:'בדיקת דפדפן', visual_qa:'בדיקה חזותית', security_scan:'סריקת אבטחה', code_review:'סקירת קוד',
    release_gate:'שער שחרור', version_release:'שמירת גרסה', cost_settlement:'חישוב עלות' },
  ar: { requirements:'المتطلبات', plan_and_quote:'الخطة وعرض السعر', architecture:'تصميم البنية', implementation:'كتابة الكود',
    unit_tests:'فحوصات في بيئة معزولة', repair:'إصلاحات', preview_smoke:'تشغيل المعاينة', behavioural_acceptance:'فحوصات السلوك',
    browser_flow:'فحص في المتصفح', visual_qa:'فحص بصري', security_scan:'فحص الأمان', code_review:'مراجعة الكود',
    release_gate:'بوابة الإطلاق', version_release:'حفظ النسخة', cost_settlement:'حساب التكلفة' },
};
// The members a plan-driven build gets (OMNI_PLAN_DRIVEN) and the plan of a product nothing builds yet. Every task key the plan
// can produce has a label in every language of the table: tests/test_task_labels.py reads the keys from the plan code.
Object.assign(TT.he, { right_to_left:'כתיבה מימין לשמאל', screen_states:'מצבי מסך', data_kept:'שמירת הנתונים',
  mobile_app_build:'בניית אפליקציה לטלפון', game_build:'בניית משחק', ai_agent_build:'בניית סוכן בינה מלאכותית', automation_build:'בניית אוטומציה',
  api_integration_build:'חיבור בין מערכות', media_build:'יצירת מדיה', '3d_experience_build':'בניית חוויה תלת-ממדית' });
Object.assign(TT.ar, { right_to_left:'الكتابة من اليمين إلى اليسار', screen_states:'حالات الشاشة', data_kept:'حفظ البيانات',
  mobile_app_build:'بناء تطبيق للهاتف', game_build:'بناء لعبة', ai_agent_build:'بناء وكيل ذكاء اصطناعي', automation_build:'بناء أتمتة',
  api_integration_build:'ربط بين الأنظمة', media_build:'إنتاج وسائط', '3d_experience_build':'بناء تجربة ثلاثية الأبعاد' });
const ttLabel = k => (TT[S.lang] && TT[S.lang][k]) || String(k).replace(/_/g, ' ');
async function loadTasks() {
  if (!S.build || !S.build.id) return;
  const project = S.projectId;
  try { const tasks = await api(`/api/v28/projects/${pid()}/builds/${encodeURIComponent(S.build.id)}/plan`);
    if (stillOn(project)) S.tasks = tasks; }
  catch { S.tasks = null; }
}
function renderTasks() {
  const box = $('taskBoard'); if (!box) return;
  const tasks = (S.tasks && S.tasks.bound && S.tasks.tasks) || [];
  if (!tasks.length) { box.replaceChildren(); return; }
  const cls = st => ({ SUCCEEDED: 'ok', RUNNING: 'warn', REPAIRING: 'warn', FAILED: 'bad', BLOCKED: 'bad' })[st] || 'muted';
  // Founder 2026-10-11: customers see "build progress"; who-does-what stays one click away.
  const done = tasks.filter(x => x.state === 'SUCCEEDED').length;
  box.replaceChildren(h('details', { class: 'tech' }, h('summary', {}, `${t('tasksTitle')} · ${done}/${tasks.length}`),
    h('ul', { class: 'taskboard' }, tasks.map(x => h('li', {},
      h('span', { class: 'dept' }, x.department), h('span', {}, ttLabel(x.task_type)),
      h('span', { class: `pill ${cls(x.state)}` }, t(`ts_${x.state}`) || x.state))))));
}

/* ---------- context tabs (requirements / plan / build / change / versions / details) ---------- */
const TABS = [['built', ['builtPanel', 'newBuildRow']], ['req', ['discoveryPanel']], ['plan', ['archPanel', 'planPanel']],
  ['build', ['progressPanel']], ['change', ['modifyPanel']], ['versions', ['versionsPanel']], ['details', ['evidencePanel']]];
function renderTabs() {
  const nav = $('ctxTabs'); if (!nav) return;
  $('ctxTitle').textContent=S.tab==='req'?t('editAll'):S.tab?t(`tab_${S.tab}`):t('editAll');
  const avail = TABS.filter(([, ids]) => ids.some(id => $(id) && !$(id).hidden));
  if (S.tab && !avail.find(([k]) => k === S.tab)) S.tab = null;
  const cards = avail.filter(([key]) => key !== 'versions');
  $('projectCards').hidden = !cards.length;
  nav.replaceChildren(...cards.map(([k]) => h('button', { type: 'button', 'aria-pressed': S.tab === k ? 'true' : 'false',
    'aria-controls': 'ctx', onclick: () => { $('projectCards').open = false; openTab(S.tab === k ? null : k); } }, t(`tab_${k}`))));
  for (const [k, ids] of TABS) for (const id of ids) { const el = $(id); if (el) el.classList.toggle('active', S.tab === k); }
  $('ctx').classList.toggle('open', Boolean(S.tab));
  document.querySelector('.composerHint').hidden = Boolean(S.build || S.versions.length);
}
function openTab(k) {
  S.tab = k;
  if (k === 'versions') window.VE?.setPane('versions');
  else if ($('workspaceView').dataset.pane === 'versions') window.VE?.setPane('chat');
  renderTabs();
}
const tabObserver = new MutationObserver(() => renderTabs());

/* ---------- workspace shell: sidebar, splitter, preview size ---------- */
let sidebarOpener=null;
function syncSidebar() {
  const mobile=matchMedia('(max-width:900px)').matches,ws=$('workspaceView');
  const open=mobile?ws.classList.contains('sb-open'):!ws.classList.contains('sb-collapsed');
  $('sbScrim').hidden=!(mobile&&open);$('sidebar').inert=!open;
  $('sidebar').setAttribute('aria-hidden',String(!open));
  for(const id of ['sbOpen','mobileMenuBtn','sbCollapse'])$(id).setAttribute('aria-expanded',String(open));
  if(mobile&&open){$('sidebar').setAttribute('role','dialog');$('sidebar').setAttribute('aria-modal','true');}
  else{$('sidebar').removeAttribute('role');$('sidebar').removeAttribute('aria-modal');}
}
function openSidebar(e) {
  sidebarOpener=e?.currentTarget||$('sbOpen');const ws=$('workspaceView');
  if(matchMedia('(max-width:900px)').matches)ws.classList.add('sb-open');
  else{ws.classList.remove('sb-collapsed');try{localStorage.removeItem('148ai_sb');}catch{}}
  syncSidebar();$('sbCollapse').focus();
  refreshWorkspaceBalance();
}
function closeSidebarMobile() {
  const wasOpen=$('workspaceView').classList.contains('sb-open');
  $('workspaceView').classList.remove('sb-open');syncSidebar();
  if(wasOpen&&sidebarOpener)sidebarOpener.focus();
}
function syncStageButtons() {
  const ws = $('workspaceView'); if (!ws) return;
  const hidden = ws.classList.contains('stage-hidden') && !matchMedia('(max-width:900px)').matches;
  $('togglePreviewBtn').setAttribute('aria-expanded', hidden ? 'false' : 'true');
  const max = ws.classList.contains('stage-max');
  $('expandPreviewBtn').setAttribute('aria-pressed', max ? 'true' : 'false');
  $('expandPreviewBtn').textContent = max ? '⤡' : '⤢';
  $('expandPreviewBtn').setAttribute('aria-label', t(max ? 'shrinkPreview' : 'expandPreview'));
  $('expandPreviewBtn').title = t(max ? 'shrinkPreview' : 'expandPreview');
}
function setStageWidth(pct) {
  const v = Math.max(24, Math.min(60, pct));  // the conversation always keeps a usable width
  document.documentElement.style.setProperty('--stage-w', `${v}%`);
  try { localStorage.setItem('148ai_stage_w', String(v)); } catch { /* convenience only */ }
}
function touchTyping() {
  // a phone or tablet: a coarse pointer and no fine one (a laptop with a touch screen keeps Enter = send)
  return matchMedia('(pointer: coarse)').matches && !matchMedia('(pointer: fine)').matches;
}
/* The owner, 2026-11-23 (iPhone): after the keyboard closed, the whole workspace stayed pushed up -- the composer and
   the tabs in the middle of the screen, an empty band below, the header gone. iOS scrolls the page to keep the field
   above the keyboard even when the page itself cannot scroll, and does not scroll it back. The workspace takes the
   height that is really visible (--vvh) and the page is put back at the top whenever that height changes. */
function syncViewport() {
  const vv = window.visualViewport;
  if (vv) {
    document.documentElement.style.setProperty('--vvh', `${Math.round(vv.height)}px`);
    document.documentElement.style.setProperty('--vvw', `${Math.round(vv.width)}px`);
    document.documentElement.style.setProperty('--vvt', `${Math.round(vv.offsetTop || 0)}px`);
    document.documentElement.style.setProperty('--vvl', `${Math.round(vv.offsetLeft || 0)}px`);
  }
  if (document.body.classList.contains('signed-in') && (window.scrollY || document.documentElement.scrollTop || document.body.scrollTop)) {
    window.scrollTo(0, 0); document.documentElement.scrollTop = 0; document.body.scrollTop = 0;
  }
  if ($('chatForm') && $('chatForm').classList.contains('composerExpanded')) autoGrow();
}
if (window.visualViewport) { window.visualViewport.addEventListener('resize', syncViewport); window.visualViewport.addEventListener('scroll', syncViewport); }
window.addEventListener('orientationchange', () => setTimeout(syncViewport, 120));
syncViewport();
function updateComposerExpandButton(expanded) {
  const button = $('chatExpand');
  if (!button) return;
  button.setAttribute('aria-pressed', expanded ? 'true' : 'false');
  button.setAttribute('aria-label', t(expanded ? 'collapseWriting' : 'expandWriting'));
  button.title = t(expanded ? 'collapseWriting' : 'expandWriting');
  button.firstElementChild.textContent = expanded ? '↙' : '↗';
  if (expanded) $('chatForm').setAttribute('aria-label', t('writingDialog'));
}
function isolateComposer(expanded) {
  const form = $('chatForm');
  if (!form) return;
  const backdrop = $('composerBackdrop'), message = $('composerMsg'), anchor = $('composerMsgAnchor');
  if (backdrop) backdrop.hidden = !expanded;
  const lines = [$('voiceNote')];
  if (expanded) form.append(...lines); else form.after(...lines);
  // the wide writing box covers the line that says an answer is on its way: it goes in with the box, beside the buttons
  if ($('chatAnswering')) { if (expanded) form.append($('chatAnswering')); else $('attachTray').before($('chatAnswering')); }
  if (message && anchor) (expanded ? form : anchor.parentNode).insertBefore(message, expanded ? null : anchor.nextSibling);
  if (expanded) {
    form.setAttribute('role', 'dialog');
    form.setAttribute('aria-modal', 'true');
    form.setAttribute('aria-label', t('writingDialog'));
  } else {
    form.removeAttribute('role');
    form.removeAttribute('aria-modal');
    form.removeAttribute('aria-label');
  }
}
function setComposerExpanded(expanded) {
  const form = $('chatForm'), button = $('chatExpand');
  if (!form || !button) return;
  form.classList.toggle('composerExpanded', Boolean(expanded));
  updateComposerExpandButton(expanded);
  isolateComposer(expanded);
  autoGrow();
  if (expanded) requestAnimationFrame(() => $('chatInput').focus());
}
function autoGrow() {
  const el = $('chatInput');
  if (!el) return;
  const expanded = $('chatForm').classList.contains('composerExpanded');
  if (expanded) el.style.height = '100%';
  else {
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 192)}px`;
  }
  updateChatCount();
}
// The character counter (the owner, 2026-11-27; #542 raised the requests the platform takes and said nothing). The limit
// is the one the conversation view carries (limits.message_chars = V28ConversationMessage.message max_length); with no
// number from the view the box's own maxlength is used, and with neither the counter stays hidden (never a guessed
// limit). It is silent until the message is within the last tenth of the limit.
const CHAT_COUNT_WARN_FROM = 0.9;
function chatCountState(length, max) {
  if (!Number.isInteger(max) || max < 1 || !Number.isInteger(length) || length < 0) return { state: 'hidden', left: null };
  if (length >= max) return { state: 'limit', left: 0 };
  return length >= Math.floor(max * CHAT_COUNT_WARN_FROM) ? { state: 'near', left: max - length } : { state: 'ok', left: max - length };
}
function chatLimit() {
  const fromView = S.chat && S.chat.limits && Number(S.chat.limits.message_chars);
  return Number.isInteger(fromView) && fromView > 0 ? fromView : Number($('chatInput').getAttribute('maxlength'));
}
function updateChatCount() {
  const box = $('chatCount'), input = $('chatInput'); if (!box || !input) return;
  const max = chatLimit();
  if (Number.isInteger(max) && max > 0) input.maxLength = max;
  const c = chatCountState([...input.value].length, max);       // code points, as the server counts characters
  box.hidden = c.state === 'hidden' || c.state === 'ok';
  box.classList.toggle('limit', c.state === 'limit');
  box.textContent = c.state === 'limit' ? t('charsAtLimit')(max.toLocaleString('en-US'))
    : c.state === 'near' ? t('charsLeft')(c.left.toLocaleString('en-US')) : '';
}
// "Load earlier messages": the conversation view carries the latest page and the cursor to the one before it
// (history.has_older / history.before -> GET .../conversation/messages?before=). A page read here stays when a later
// answer brings the latest page again, as long as the two pages touch.
let olderBusy = false;
function keepLoadedOlder(view) {
  const older = S.olderLoaded || [];
  const first = ((view && view.messages) || []).find(m => m.id != null);
  const touches = view && view.history && view.history.before != null && view.history.before <= S.olderBound;
  if (!older.length || !first || !touches) { S.olderLoaded = []; S.olderHistory = null; S.olderBound = null; return view; }
  return { ...view, messages: [...older.filter(m => m.id < first.id), ...view.messages], history: S.olderHistory };
}
async function loadEarlier() {
  const project = S.projectId, hist = S.chat && S.chat.history;
  if (olderBusy || !project || !hist || !hist.has_older || hist.before == null) return;
  olderBusy = true; renderChat(); $('composerMsg').textContent = '';
  try {
    const page = await api(`${convPath()}/messages?before=${encodeURIComponent(hist.before)}&limit=100&${convLangQuery()}`);
    if (!stillOn(project)) return;
    if (!page || !Array.isArray(page.messages) || typeof page.has_older !== 'boolean') throw new Error('invalid history page');
    if (!S.olderLoaded || !S.olderLoaded.length) S.olderBound = hist.before;
    const have = new Set(S.chat.messages.filter(m => m.id != null).map(m => m.id));
    const fresh = page.messages.filter(m => !have.has(m.id));
    // a page that brings nothing new and points to the same cursor is the end (a loop must have a bound)
    const stuck = !fresh.length && page.before === hist.before;
    S.olderLoaded = [...fresh, ...(S.olderLoaded || [])];
    S.olderHistory = { has_older: page.has_older && !stuck, before: stuck ? null : page.before };
    S.chat = { ...S.chat, messages: [...fresh, ...S.chat.messages], history: S.olderHistory };
    S.keepScroll = true;
  } catch (e) { if (stillOn(project)) $('composerMsg').textContent = explain(e); }
  finally { olderBusy = false; if (stillOn(project)) renderChat(); }
}
/* ---------- speaking instead of typing (the owner, 2026-12-23) ----------
   The browser's own recognition: nothing is recorded or sent by this page, and nothing is sent to the conversation by
   itself. The words go into the box, where they can be edited. Safari on a phone ends a recording by itself after a
   silence (the person presses again to go on) and may never answer at all, so every session has a bound. */
const VOICE_LANGS = { he: 'he-IL', en: 'en-US', ar: 'ar-SA' };
const VOICE_ERRORS = { 'not-allowed': 'voiceErrDenied', 'service-not-allowed': 'voiceErrService', 'no-speech': 'voiceErrSilence',
  'audio-capture': 'voiceErrNoMic', network: 'voiceErrNetwork', 'language-not-supported': 'voiceErrLang' };
const VOICE_IDLE_MS = 30000;              // no event from the browser for this long: the session is over, and it is said
const VOICE_DRAFT = '148ai_voice_draft', VOICE_SEEN = '148ai_voice_note';
let voiceSession = null;                  // the one session whose words may still reach the box
const voiceApi = () => window.SpeechRecognition || window.webkitSpeechRecognition;

/* A dictated draft outlives a reload (iOS drops background pages): one draft, of one account and one project, kept in
   this browser until it is sent or deleted. Storage that is blocked costs only that. */
function voiceStored() {
  try { return JSON.parse(localStorage.getItem(VOICE_DRAFT)); } catch { return null; }
}
function voiceDraftFor(project) {
  const d = voiceStored();
  return d && S.me && d.account === S.me.id && d.project === project ? d.text : '';
}
function voiceForget() { try { localStorage.removeItem(VOICE_DRAFT); } catch { /* nothing was kept */ } }
function voiceStore(text, project) {
  try { localStorage.setItem(VOICE_DRAFT, JSON.stringify({ account: S.me && S.me.id, project, text })); }
  catch { /* the box still holds it */ }
}
function voiceKeep() {
  const text = $('chatInput').value;
  if (!text) { voiceForget(); return; }
  voiceStore(text, S.projectId);
}
// The person or a suggestion rewrote the box: nothing heard may land on it, and the kept draft is what it says now.
function voiceReplaced() {
  const kept = voiceStored();
  if (!voiceSession || !voiceSession.record) voiceDrop();      // a recording is kept: its words are offered, never put over an edit
  if (kept && kept.project === S.projectId) voiceKeep();
}
// is the kept draft of this project the message that is on its way right now?
function voiceSending(project) {
  return Boolean(S.inFlight && S.inFlight.project === project && S.inFlight.text === voiceDraftFor(project).trim());
}
// The one line of the microphone, in every state: what it is doing, or why it did not work and what can be pressed.
function voiceShow(listening, status, { failed = false, act = null } = {}) {
  $('micBtn').setAttribute('aria-pressed', listening ? 'true' : 'false');
  $('voiceBar').hidden = !status;
  $('voiceBar').classList.toggle('failed', failed);
  $('voiceStatus').textContent = status ? t(status) : '';
  $('voiceClock').textContent = '';
  $('voiceAct').hidden = !act;
  $('voiceAct').textContent = act ? t(act) : '';
}
// The button goes back to rest; words still on their way from this session are accepted.
function voiceEnd(session, status) {
  clearTimeout(session.timer);
  session.listening = false;
  voiceShow(false, status);
}
function voiceFail(session, key, act) {
  voiceEnd(session);
  session.failed = true;
  voiceShow(false, key, { failed: true, act });
}
function voiceStop() {
  const s = voiceSession;
  if (!s || !s.listening) return;
  if (s.record) { voiceRecordStop(s, 'voiceTranscribing'); return; }
  voiceEnd(s);
  try { s.rec.stop(); } catch { /* it had already stopped */ }
}
// Nothing more from the current session reaches the box.
function voiceDrop() {
  const s = voiceSession;
  if (!s) { voiceShow(false); return; }   // a line that spoke of words already in the box
  voiceSession = null;
  voiceEnd(s);
  if (s.record) { voiceRelease(s); return; }
  try { s.rec.abort(); } catch { /* it had already stopped */ }
}
function voiceJoin(base, heard) {
  return !heard ? base : base && !/\s$/.test(base) ? `${base} ${heard}` : base + heard;
}
function voiceWrite(session, results) {
  let all = '';
  for (const result of Array.from(results)) {
    const part = String(result[0].transcript || '').trim();
    if (!part) continue;
    // Safari on a phone can repeat what it already said inside the next result
    if (all && part.startsWith(`${all} `)) all = part;
    else all = all ? `${all} ${part}` : part;
  }
  const heard = all;
  if (!heard) return;                     // an empty result takes nothing away
  if (session.project !== S.projectId) { voiceDrop(); return; }
  const text = voiceJoin(session.base, heard);
  const max = chatLimit();
  const cut = [...text].length > max;
  $('chatInput').value = cut ? [...text].slice(0, max).join('') : text;
  autoGrow(); voiceKeep();
  if (cut) { voiceStop(); voiceSession = null; voiceShow(false, 'voiceErrLimit', { failed: true }); }
}
function voiceStart() {
  if (voiceKept()) {                      // words that wait are put in the box first; while a message is on its way nothing is lost
    if (S.uploading || S.creatingProject || chatBusy) return;
    if (voiceSession.words) voicePut(voiceSession);
    else if (!voiceSession.warned) { voiceSession.warned = true; voiceShow(false, 'voiceErrWaiting', { failed: true, act: 'voiceAgain' }); return; }
  }
  voiceDrop();
  if (chatBusy || S.creatingProject || S.uploading) { voiceShow(false, 'voiceErrBusy', { failed: true }); return; }   // no words over a message on its way
  $('composerMsg').textContent = '';
  if (voiceRecords()) { voiceRecord(); return; }
  const Recognition = voiceApi();
  const session = { base: $('chatInput').value, project: S.projectId, listening: true, failed: false, timer: 0, rec: null };
  voiceSession = session;
  const mine = () => voiceSession === session;
  const alive = () => {                   // every sign of life restarts the bound
    clearTimeout(session.timer);
    if (session.listening) session.timer = setTimeout(() => {
      if (!mine()) return;
      voiceDrop(); voiceFail(session, 'voiceErrNoAnswer');
    }, VOICE_IDLE_MS);
  };
  try {
    const rec = session.rec = new Recognition();
    rec.lang = VOICE_LANGS[S.lang] || VOICE_LANGS.he;
    rec.interimResults = true;
    rec.continuous = false;               // Safari on a phone ends after a silence in any case
    rec.onstart = () => { if (mine()) alive(); };
    rec.onresult = event => { if (!mine()) return; alive(); voiceWrite(session, event.results); };
    rec.onerror = event => {
      if (!mine() || (event.error === 'aborted' && !session.listening)) return;
      voiceFail(session, VOICE_ERRORS[event.error] || 'voiceErrOther');
    };
    rec.onend = () => { if (mine() && session.listening) voiceEnd(session, 'voiceEnded'); };
    voiceShow(true, 'voiceListening');
    alive();
    rec.start();                          // inside the press: a phone allows the microphone only from a gesture
  } catch {
    voiceFail(session, 'voiceErrStart');
    return;
  }
  voiceNoteOnce('voicePrivacy', VOICE_SEEN);
}
function voiceNoteOnce(key, mark) {        // who hears the audio, said once for each of the two routes
  let seen = false;
  try { seen = localStorage.getItem(mark) === '1'; localStorage.setItem(mark, '1'); } catch { /* shown again */ }
  $('voiceNote').dataset.i18n = key; $('voiceNote').textContent = t(key);
  if (!seen) $('voiceNote').hidden = false;
}

/* The recording route (the owner, 2026-12-24): where the server says that this account's recordings are transcribed (S.me.voice), the
   page records, sends the audio when the person presses again, and puts the words in the box. The recording stays in this page's memory
   until its words arrive, so a failure is sent again without speaking again. */
const VOICE_TYPES = ['audio/webm;codecs=opus', 'audio/mp4', 'audio/ogg;codecs=opus'];
const VOICE_BITS = 32000, VOICE_BITS_UNKNOWN = 256000;    // asked for; assumed when the browser does not say what it records at
const VOICE_CODES = { voice_cap: 'voiceErrCap', voice_too_large: 'voiceErrBig', voice_unsupported_type: 'voiceErrFormat',
  voice_empty: 'voiceErrSilence' };
const VOICE_SAID = { voice_cap_daily: 'voiceErrDay' };      // the recording stays
const VOICE_OFF = ['voice_not_connected', 'voice_not_enabled'];
const VOICE_MIC_ERRORS = { NotAllowedError: 'voiceErrDenied', SecurityError: 'voiceErrDenied', NotFoundError: 'voiceErrNoMic',
  NotReadableError: 'voiceErrNoMic' };
const voiceRecords = () => Boolean(S.me && S.me.voice && window.MediaRecorder && navigator.mediaDevices && navigator.mediaDevices.getUserMedia);
const voiceBusy = () => Boolean(voiceSession && voiceSession.record && (voiceSession.listening || voiceSession.sending));
// The session whose recording, or whose words, still wait here.
const voiceKept = () => (voiceSession && voiceSession.record && !voiceBusy() && (voiceSession.audio || voiceSession.words) ? voiceSession : null);
function voiceBack(kept) {                 // after a typed message: the recording is offered again, in its own project
  if (!kept || voiceSession || !kept.audio || !S.me || kept.project !== S.projectId) return;
  voiceSession = kept;
  voiceFail(kept, 'voiceStopped', 'voiceAgain');
}
function voiceCancel(session) {            // the person stops waiting; the recording stays and can be sent again
  session.run += 1; session.sending = false; session.status = '';
  if (session.upload) session.upload.abort();
  voiceShow(false, 'voiceStopped', { act: 'voiceAgain' });
}
function voiceButton() { $('micBtn').hidden = !voiceApi() && !voiceRecords(); }
function voiceRelease(session) {           // the microphone closes, and so does an upload nobody waits for
  clearInterval(session.clock); clearTimeout(session.timer);
  if (session.upload) session.upload.abort();
  try { if (session.rec && session.rec.state !== 'inactive') session.rec.stop(); } catch { /* it had already stopped */ }
  if (session.stream) session.stream.getTracks().forEach(track => track.stop());
}
// How long this recorder may run: the server's bound, or less when the browser records at a rate that would pass the size of one request.
function voiceSeconds(rec, limits) {
  const bits = rec.audioBitsPerSecond || VOICE_BITS_UNKNOWN;
  return Math.min(limits.max_seconds, Math.floor(limits.max_bytes * 8 * 0.9 / bits));
}
async function voiceRecord() {
  const session = { record: true, base: $('chatInput').value, project: S.projectId, listening: true, sending: false, run: 0, parts: [] };
  voiceSession = session;
  const mine = () => voiceSession === session;
  voiceShow(true, 'voiceAsking');
  voiceNoteOnce('voicePrivacyServer', `${VOICE_SEEN}_server`);
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    session.stream = stream;
    if (!mine() || !session.listening) { voiceRelease(session); return; }      // stopped while the permission was open
    const type = VOICE_TYPES.find(x => MediaRecorder.isTypeSupported(x));
    const rec = session.rec = new MediaRecorder(stream, { ...(type ? { mimeType: type } : {}), audioBitsPerSecond: VOICE_BITS });
    rec.ondataavailable = event => { if (event.data && event.data.size) session.parts.push(event.data); };
    rec.onstop = () => {                                       // by a press, by the bound, or by the phone itself (a call, a locked screen)
      voiceRelease(session);
      if (!mine()) return;
      session.listening = false;
      session.audio = new Blob(session.parts, { type: rec.mimeType || type || '' });
      session.parts = [];
      if (!session.audio.size) { voiceFail(session, 'voiceErrSilence'); return; }
      voiceSend(session);
    };
    rec.start();
    const from = Date.now(), seconds = voiceSeconds(rec, S.me.voice);
    voiceShow(true, 'voiceListening');
    const tick = () => { const n = Math.floor((Date.now() - from) / 1000);
      $('voiceClock').textContent = `${Math.floor(n / 60)}:${String(n % 60).padStart(2, '0')}`; };
    tick(); session.clock = setInterval(tick, 1000);
    session.timer = setTimeout(() => { if (mine() && session.listening) voiceRecordStop(session, 'voiceBound'); }, seconds * 1000);
  } catch (e) {
    voiceRelease(session);
    if (mine()) voiceFail(session, VOICE_MIC_ERRORS[e && e.name] || 'voiceErrStart');
  }
}
function voiceRecordStop(session, status) {
  session.listening = false;
  clearInterval(session.clock); clearTimeout(session.timer);
  if (!session.rec) { voiceDrop(); voiceShow(false, 'voiceErrEarly', { failed: true }); return; }   // the permission was never answered: nothing was recorded
  session.sending = true; session.status = status;
  voiceShow(false, status);
  session.timer = setTimeout(() => {                           // a recorder that never says it stopped
    if (voiceSession !== session) return;
    session.sending = false; voiceRelease(session); voiceFail(session, 'voiceErrLost');
  }, 8000);
  try { session.rec.stop(); } catch { session.sending = false; voiceFail(session, 'voiceErrStart'); }
}
async function voicePost(session) {
  let late = false;
  const ctl = session.upload = new AbortController(), timer = setTimeout(() => { late = true; ctl.abort(); }, 125000);
  try {
    const res = await fetch(`/api/v28/voice?project_id=${encodeURIComponent(session.project)}&lang=${S.lang}`, { method: 'POST',
      credentials: 'same-origin', headers: { 'Content-Type': session.audio.type || 'application/octet-stream' }, body: session.audio, signal: ctl.signal });
    let data = null;
    try { data = await res.json(); } catch { /* not ours: judged by its status */ }
    if (res.ok && data && typeof data.text === 'string') return data.text;
    throw new ApiError(res.ok ? 502 : res.status, data && data.detail);
  } catch (e) { throw e instanceof ApiError ? e : new ApiError(0, late ? 'timeout' : 'network'); }
  finally { clearTimeout(timer); if (session.upload === ctl) session.upload = null; }
}
async function voiceSend(session) {
  const run = session.run += 1, mine = () => voiceSession === session && session.run === run;
  session.sending = true; session.failed = session.warned = false;
  voiceShow(false, session.status || 'voiceTranscribing', { act: 'voiceCancel' });
  try {
    let text;
    for (let attempt = 0; ; attempt++) {
      try { text = await voicePost(session); break; }
      catch (err) {                      // a phone drops an open request in the background; the same recording is not paid for twice
        if (err.detail === 'timeout') throw err;             // it had its whole time: the person decides
        if (!mine() || err.status !== 0 || attempt >= 2) throw err;
        await whenVisible();
        await new Promise(r => setTimeout(r, 1500));
        if (!mine()) return;
      }
    }
    if (!mine()) return;
    session.sending = false; session.audio = null;
    if (!text) { voiceFail(session, 'voiceErrSilence'); return; }
    session.words = text;
    if ($('chatInput').value === session.base && !chatBusy) voicePut(session);
    else voiceShow(false, 'voiceReady', { act: 'voiceAdd' });
  } catch (err) {
    if (!mine()) return;
    session.sending = false; session.status = '';
    if (err.status === 401) { signOutLocal(); return; }
    const code = err.detail && err.detail.error, final = VOICE_CODES[code];
    if (final) session.audio = null;
    voiceFail(session, final || VOICE_SAID[code] || (VOICE_OFF.includes(code) ? 'voiceErrOff' : 'voiceErrSend'), final ? null : 'voiceAgain');
  }
}
function voicePut(session) {              // after whatever the box holds now
  session.base = $('chatInput').value;
  voiceWrite(session, [[{ transcript: session.words }]]);
  if (voiceSession !== session) return;   // cut at the longest message: said by voiceWrite
  voiceSession = null;
  voiceShow(false, 'voiceDone');
}
function wireVoice() {
  voiceButton();
  $('voiceAct').addEventListener('click', () => {
    const s = voiceSession;
    if (!s || !s.record || s.listening) return;
    if (s.sending) { voiceCancel(s); return; }
    if (chatBusy) return;
    if (s.words) voicePut(s); else if (s.audio) { s.base = $('chatInput').value; voiceSend(s); }
  });
  $('micBtn').addEventListener('click', () => {
    if (voiceSession && voiceSession.listening) voiceStop(); else if (!voiceBusy()) voiceStart();
  });
  $('chatInput').addEventListener('input', () => {
    voiceReplaced();                 // the person's own edit wins
  });
  // a locked screen or another app: stop listening; the text stays in the box
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') voiceStop(); });
  window.addEventListener('pagehide', voiceStop);
}
function wireWorkspace() {
  const ws = $('workspaceView');
  try { const w = Number(localStorage.getItem('148ai_stage_w')); if (w) setStageWidth(w); } catch { /* default width */ }
  try { if (localStorage.getItem('148ai_sb') === 'collapsed') ws.classList.add('sb-collapsed'); } catch { /* default */ }
  $('chatForm').addEventListener('submit', submitChat);
  // The owner, 2026-11-23 (phone): Enter on a phone's keyboard is a new line, as in every messaging app; the send
  // button sends. On a computer Enter still sends and Shift+Enter is a new line.
  $('chatInput').addEventListener('keydown', e => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && !touchTyping()) submitChat(e); });
  $('chatInput').addEventListener('focusout', () => setTimeout(syncViewport, 60));
  $('chatInput').addEventListener('input', autoGrow);
  wireVoice();
  $('chatExpand').addEventListener('click', () => {
    setComposerExpanded(!$('chatForm').classList.contains('composerExpanded'));
  });
  document.addEventListener('keydown', e => {
    const form = $('chatForm');
    if (!form.classList.contains('composerExpanded')) return;
    if (e.key === 'Escape') {
      e.preventDefault();
      setComposerExpanded(false);
      $('chatExpand').focus();
      return;
    }
    if (e.key === 'Tab') {
      const focusable = [...form.querySelectorAll('textarea, button:not(:disabled), input:not([hidden])')]
        .filter(node => node.offsetParent !== null);
      if (!focusable.length) return;
      const first = focusable[0], last = focusable[focusable.length - 1];
      if (!focusable.includes(document.activeElement)) { e.preventDefault(); (e.shiftKey ? last : first).focus(); }
      else if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    }
  });
  $('sbSearch').addEventListener('input', renderSidebarProjects);
  const menuMore = () => {
    const sb = $('sidebar'), foot = sb.querySelector('.sbFoot'), links = sb.querySelector('.sbLinks');
    sb.classList.toggle('more', links.getBoundingClientRect().bottom > foot.getBoundingClientRect().top + 4);
  };
  $('sidebar').addEventListener('scroll', menuMore, { passive: true });
  window.addEventListener('resize', menuMore);
  if (window.ResizeObserver) { const seen = new ResizeObserver(menuMore); for (const n of [$('sidebar'), $('sidebar').querySelector('.sbScroll'), $('sidebar').querySelector('.sbFoot')]) seen.observe(n); }
  $('sbAll').addEventListener('click', () => openWorkspaceDialog('allProjects'));
  $('sbTemplates').addEventListener('click', () => openWorkspaceDialog('workspaceTemplates'));
  $('sbDomains').addEventListener('click', () => openWorkspaceDialog('workspaceDomains'));
  $('sbCharacters').addEventListener('click', () => openWorkspaceDialog('savedCharacters'));
  $('sbCollapse').addEventListener('click', () => {
    if(matchMedia('(max-width:900px)').matches){closeSidebarMobile();return;}
    ws.classList.add('sb-collapsed');try{localStorage.setItem('148ai_sb','collapsed');}catch{}
    syncSidebar();$('sbOpen').focus();
  });
  $('sbOpen').addEventListener('click',openSidebar);
  $('mobileMenuBtn').addEventListener('click',openSidebar);
  matchMedia('(max-width:900px)').addEventListener('change',()=>{closeSidebarMobile();syncSidebar();});
  document.addEventListener('keydown',e=>{
    if(!ws.classList.contains('sb-open')||!matchMedia('(max-width:900px)').matches)return;
    if(e.key==='Escape'){e.preventDefault();closeSidebarMobile();}
    if(e.key==='Tab'){
      const items=[...$('sidebar').querySelectorAll('button,input,a[href],summary')].filter(el=>!el.disabled&&el.getClientRects().length);
      const first=items[0],last=items[items.length-1];
      if(e.shiftKey&&document.activeElement===first){e.preventDefault();last.focus();}
      else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first.focus();}
    }
  });
  syncSidebar();
  $('sbScrim').addEventListener('click', closeSidebarMobile);
  $('langBtn2').addEventListener('change', e => { $('langBtn').value = e.target.value; $('langBtn').dispatchEvent(new Event('change')); });
  // the skip link moves focus to the content; its default (href="#main") would replace #project=<id> and a reload would lose the project
  document.querySelector('a.skip')?.addEventListener('click', e => { e.preventDefault(); const m = $('main'); m.setAttribute('tabindex', '-1'); m.focus(); });
  $('logoutBtn2').addEventListener('click', logout);
  $('togglePreviewBtn').addEventListener('click', () => {
    if (matchMedia('(max-width:900px)').matches) ws.classList.toggle('stage-mobile');
    else { ws.classList.toggle('stage-hidden'); ws.classList.remove('stage-max'); }
    syncStageButtons();
  });
  $('closePreviewBtn').addEventListener('click', () => { ws.classList.remove('stage-max', 'stage-mobile'); if (!matchMedia('(max-width:900px)').matches) ws.classList.add('stage-hidden'); syncStageButtons(); });
  $('expandPreviewBtn').addEventListener('click', () => { ws.classList.toggle('stage-max'); syncStageButtons(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && ws.classList.contains('stage-max')) { ws.classList.remove('stage-max'); syncStageButtons(); } });
  // Drag the separator: the preview width follows the pointer (keyboard: arrows).
  const sp = $('splitter');
  const rtl = () => document.documentElement.dir === 'rtl';
  sp.addEventListener('pointerdown', e => {
    sp.setPointerCapture(e.pointerId); sp.classList.add('drag');
    const frame = $('previewFrame'); frame.style.pointerEvents = 'none';
    const move = ev => {
      const r = ws.getBoundingClientRect();
      const fromEdge = rtl() ? ev.clientX - r.left : r.right - ev.clientX;
      setStageWidth(fromEdge / r.width * 100);
    };
    const up = () => { sp.classList.remove('drag'); frame.style.pointerEvents = ''; sp.removeEventListener('pointermove', move); sp.removeEventListener('pointerup', up); };
    sp.addEventListener('pointermove', move); sp.addEventListener('pointerup', up);
  });
  sp.addEventListener('keydown', e => {
    const cur = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--stage-w')) || 42;
    const grow = (e.key === 'ArrowLeft') !== rtl() ? 1 : -1;
    if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') { e.preventDefault(); setStageWidth(cur + 3 * grow); }
  });
  for (const [, ids] of TABS) for (const id of ids) if ($(id)) tabObserver.observe($(id), { attributes: true, attributeFilter: ['hidden'] });
  syncStageButtons();
}

/* ---------- wiring ---------- */
function wire() {
  $('ctxMinimize').addEventListener('click',()=>openTab(null));
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && S.tab && $('ctx').classList.contains('open')) openTab(null); });
  $('authForm').addEventListener('submit', e => { e.preventDefault(); authSubmit($('nameRow').hidden ? 'login' : 'register'); });   // Enter in sign-up creates the account
  $('passwordToggle').addEventListener('click', () => {
    const input = $('password'), toggle = $('passwordToggle');
    const showing = input.type === 'password';
    input.type = showing ? 'text' : 'password';
    toggle.setAttribute('aria-pressed', String(showing));
    const label = t(showing ? 'hidePassword' : 'showPassword');
    toggle.setAttribute('aria-label', label); toggle.title = label;
    input.focus({ preventScroll: true });
  });
  // 2026-12-05 (owner): sign-in asks only for email and password; the first name appears when the customer chooses to
  // create an account, together with the other sign-up questions, and the second press creates it.
  $('registerBtn').addEventListener('click', () => {
    if ($('nameRow').hidden) {
      $('nameRow').hidden = false;
      $('authTitle').dataset.i18n = 'signupTitle'; $('authTitle').textContent = t('signupTitle');
      $('authMsg').textContent = '';
      $('firstName').focus();
      return;
    }
    authSubmit('register');
  });
  $('logoutBtn').addEventListener('click', logout);
  $('langBtn').addEventListener('change', e => { if (!(e.target.value in LANGS)) return; S.langPicked = true; S.lang = e.target.value; localStorage.setItem('148ai_lang', S.lang); applyLang(); });
  $('projectSelect').addEventListener('change', e => selectProject(e.target.value));
  $('projectMenuBtn').addEventListener('click', openProjectDialog);
  for (const b of [$('textSizeBtn'), $('textSizeBtn2')]) b.addEventListener('click', nextTextSize);
  $('themePick').addEventListener('change', e => chooseTheme(e.target.value));
  // opening the settings pushes the menu down and brings them into view (the menu scrolls; the project list keeps its height)
  $('sbSettings').addEventListener('toggle', () => { if ($('sbSettings').open) $('sbSettings').scrollIntoView({ block: 'end' }); });
  wireWorkspace();
  wireProfile();
  $('renameBtn').addEventListener('click', () => dialogAction(async () => {
    await api(`/api/v28/projects/${pid()}`, { method: 'PATCH', body: { title: $('renameInput').value.trim() } });
    await loadProjects();
  }, 'renamed'));
  $('archiveBtn').addEventListener('click', () => dialogAction(async () => {
    await api(`/api/v28/projects/${pid()}/archive`, { method: 'POST' });
    S.projectId = ''; writeProjectLink('');                 // an archived project hands over to the welcome, not to another project
    await loadProjects({ entering: true });          // the link is cleared, so this enters on the welcome
  }, 'archived'));
  $('deleteProjectBtn').addEventListener('click', deleteOpenProject);
  $('undoDeleteBtn').addEventListener('click', undoDeletion);
  $('closeNoticeBtn').addEventListener('click', hideDeleteNotice);
  // the notice lives in the page again when the projects dialog closes, so "Undo" stays reachable
  $('workspaceDialog').addEventListener('close', () => { if (!$('deleteNotice').hidden) document.body.append($('deleteNotice')); });
  $('newProjectBtn').addEventListener('click', () => dialogAction(async () => {
    await createProject($('newProjectInput').value.trim());
  }, 'created'));
  // Founder 2026-10-08: a new product never reuses the open project; it gets
  // its own named project and an empty request box.
  $('newBuildBtn').addEventListener('click', openNewProject);
  $('newProjectTopBtn').addEventListener('click', openNewProject);
  $('cancelBuildBtn').addEventListener('click', cancelBuild);
  // Directive 2026-10-09 §11: an offline state, not a frozen page.
  const syncOnline = () => { $('offlineBanner').hidden = navigator.onLine !== false; };
  window.addEventListener('online', syncOnline); window.addEventListener('offline', syncOnline); syncOnline();
  $('modifyBtn').addEventListener('click', sendModification);
  // A fresh owner link on every refresh (links expire; the cookie may be blocked in an iframe).
  $('refreshPreviewBtn').addEventListener('click', () => { S.previewAccess = null; delete $('previewFrame').dataset.access; renderPreview(); });
  $('downloadBtn').addEventListener('click', downloadZip);
  // the owner's example (screen 09): the preview as a computer or as a phone sees it -- the same page, narrower
  for (const [id, device] of [['devDesktop', 'desktop'], ['devPhone', 'phone']]) $(id).addEventListener('click', () => {
    $('workspaceView').dataset.device = device;
    $('devDesktop').setAttribute('aria-pressed', String(device === 'desktop'));
    $('devPhone').setAttribute('aria-pressed', String(device === 'phone'));
  });
  $('publishBtn').addEventListener('click', publishNotConfigured);
}

async function boot() {
  wire(); applyLang();
  localStorage.removeItem('148ai_token'); // tokens from older versions are never kept in page storage
  try { localStorage.removeItem('148ai_project'); } catch { /* the last project is no longer remembered (2026-11-29) */ }
  try { await enterWorkspace(); return; } catch { /* no valid session cookie */ }
  showView();
}
if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
document.addEventListener('DOMContentLoaded', boot);
