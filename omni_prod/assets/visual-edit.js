'use strict';
/* Visual Edit + image attachments (founder directive 2026-10-11).

   Point at something in the live preview (mouse or touch) or mark it on a
   screenshot, say what to change, and the change goes through the EXISTING
   modification pipeline (candidate -> checks -> accept/reject -> version ->
   preview). Nothing here edits code itself, guesses an element, or claims an
   image was "understood": image analysis is not enabled, and the UI says so.

   Shares app.js globals (S, T, api, h, t, $, pid, explain, ...). */

Object.assign(T.he, {
  attachImage: 'צירוף תמונה או צילום מסך', attachedImage: 'תמונה מצורפת', removeImage: 'הסרת התמונה',
  imgType: 'אפשר לצרף רק PNG, JPEG או WebP.', imgTooBig: 'התמונה גדולה מדי גם אחרי הקטנה (עד 3MB).',
  imgMax: 'אפשר לצרף עד {n} תמונות להודעה.', imgUploading: 'מעלה תמונה {i} מתוך {n}…',
  imgUploadFailed: 'לא עלו התמונות במקום {i} מתוך {n}. {why} שום תמונה לא אבדה: שלחו שוב כדי לנסות, או הסירו את מה שלא עלה.',
  imgFailed: 'לא עלתה', imgSent: 'עלתה',
  editTitle: 'עריכה', hideEditor: 'סגירת העריכה', showEditor: 'עריכה', resizeEditor: 'גרירה לשינוי רוחב העריכה',
  pickElement: 'בחירת רכיב לעריכה', picking: 'מצב בחירה: לחצו (או הקישו) על החלק שתרצו לשנות. Esc לביטול.',
  stopPicking: 'סיום בחירה',
  inspectorMissing: 'בחירה ישירה בתצוגה עדיין לא זמינה בשרת התצוגות הזה. אפשר לצרף צילום מסך ולסמן עליו, או לתאר במילים.',
  edPick: '1. מה לשנות?', edPickHint: 'לחצו "בחירת רכיב" ואז על החלק בתצוגה שתרצו לשנות. בטלפון — הקישו עליו.',
  pictureWhere: 'כתבו לאן כל תמונה הולכת, למשל "התמונה הזאת לדף על הצוות". כמה תמונות: שורה לכל אחת.',
  edShot: 'או: צילום מסך עם סימון', edShotAdd: 'צירוף צילום מסך', annotTools: 'כלי סימון', annotCanvas: 'צילום המסך — גררו כדי לסמן',
  toolRect: 'מסגרת', toolDraw: 'ציור', toolClear: 'ניקוי', remove: 'הסרה',
  edWhat: '2. מה לעשות?', edWhatPh: 'לדוגמה: שיהיה ירוק וגדול יותר', edSend: 'ביצוע השינוי',
  selected: 'נבחר', clearSel: 'ביטול', foundAt: 'נמצא בקוד', notFound: 'לא מצאתי את הרכיב בקוד בוודאות. אפשר לתאר במילים מה לשנות — לא אשנה רכיב משוער.',
  ambiguous: 'הרכיב מופיע בכמה מקומות. באיזה מהם מדובר?', noneOfThese: 'אף אחד מאלה — אתאר במילים',
  chooseOne: 'בחרו קודם באיזה מקום מדובר (או "אף אחד מאלה").', needWhat: 'כתבו בקצרה מה לשנות.',
  needVersion: 'אין עדיין גרסה לשנות. בנו את המוצר קודם.', changeRunning: 'כבר רץ שינוי. חכו שיסתיים.',
  edQueued: 'השינוי נשלח. בונים גרסה מועמדת ומריצים את הבדיקות…', edReview: 'הגרסה המועמדת עברה את הבדיקות. לאשר?',
  edAccepted: 'השינוי אושר ונשמר כגרסה חדשה.', edFailed: 'השינוי לא הצליח: ', compare: 'השוואה לפני / אחרי',
  compareOff: 'סגירת ההשוואה', undo: 'ביטול השינוי', undoConfirm: 'לחזור לגרסה שלפני השינוי? תיווצר גרסה חדשה זהה לה.',
  undone: 'חזרנו לגרסה שלפני השינוי.', before: 'לפני', after: 'אחרי', cmpStarting: 'מפעילים תצוגה של הגרסה הקודמת…',
  paneChat: 'שיחה', panePreview: 'תצוגה', paneEdit: 'עריכה', shotNote: 'צילום המסך נשמר בפרויקט ונשלח עם השינוי כהקשר (בלי ניתוח תמונה אוטומטי).',
  k_button: 'כפתור', k_a: 'קישור', k_input: 'שדה', k_textarea: 'שדה טקסט', k_select: 'רשימה', k_img: 'תמונה', k_h: 'כותרת',
  k_p: 'פסקה', k_li: 'פריט ברשימה', k_label: 'תווית', k_nav: 'תפריט', k_form: 'טופס', k_table: 'טבלה', k_any: 'רכיב',
  inPage: p => `בעמוד ${p}`, selectedDesc: 'הרכיב שנבחר', near: x => `ליד "${x}"`, inFile: f => `בקובץ ${f}`,
});
Object.assign(T.en, {
  attachImage: 'Attach an image or screenshot', attachedImage: 'Attached image', removeImage: 'Remove image',
  imgType: 'Only PNG, JPEG or WebP images can be attached.', imgTooBig: 'The image is too large even after resizing (3 MB max).',
  imgMax: 'Up to {n} images per message.', imgUploading: 'Uploading picture {i} of {n}…',
  imgUploadFailed: 'Picture {i} of {n} did not upload. {why} No picture was lost: send again to retry, or remove the one that failed.',
  imgFailed: 'failed', imgSent: 'uploaded',
  editTitle: 'Edit', hideEditor: 'Close editing', showEditor: 'Edit', resizeEditor: 'Drag to resize the editing panel',
  pickElement: 'Pick an element', picking: 'Picking: click (or tap) the part you want to change. Esc to cancel.',
  stopPicking: 'Stop picking',
  inspectorMissing: 'Picking directly in the preview is not available on this preview server yet. Attach a screenshot and mark it, or describe it.',
  edPick: '1. What to change?', edPickHint: 'Press "Pick an element", then click the part of the preview to change. On a phone, tap it.',
  pictureWhere: 'Write where each picture goes, for example "this one goes on the team page". Several pictures: a line for each.',
  edShot: 'Or: a screenshot with a mark', edShotAdd: 'Attach a screenshot', annotTools: 'Marking tools', annotCanvas: 'Screenshot — drag to mark',
  toolRect: 'Box', toolDraw: 'Draw', toolClear: 'Clear', remove: 'Remove',
  edWhat: '2. What should happen?', edWhatPh: 'For example: make it green and larger', edSend: 'Make the change',
  selected: 'Selected', clearSel: 'Clear', foundAt: 'Found in the code', notFound: 'I could not find this element in the code with certainty. Describe the change in words — I will not change a guessed element.',
  ambiguous: 'This element appears in several places. Which one?', noneOfThese: 'None of these — I will describe it',
  chooseOne: 'First choose which place you mean (or "None of these").', needWhat: 'Write briefly what to change.',
  needVersion: 'There is no version to change yet. Build the product first.', changeRunning: 'A change is already running. Wait for it to finish.',
  edQueued: 'Change sent. Building a candidate version and running the checks…', edReview: 'The candidate passed its checks. Accept it?',
  edAccepted: 'Change accepted and saved as a new version.', edFailed: 'The change did not succeed: ', compare: 'Compare before / after',
  compareOff: 'Close comparison', undo: 'Undo the change', undoConfirm: 'Go back to the version before this change? A new identical version is created.',
  undone: 'Back to the version before the change.', before: 'Before', after: 'After', cmpStarting: 'Starting a preview of the previous version…',
  paneChat: 'Chat', panePreview: 'Preview', paneEdit: 'Edit', shotNote: 'The screenshot is saved in the project and sent with the change as context (no automatic image analysis).',
  k_button: 'Button', k_a: 'Link', k_input: 'Field', k_textarea: 'Text field', k_select: 'List', k_img: 'Image', k_h: 'Heading',
  k_p: 'Paragraph', k_li: 'List item', k_label: 'Label', k_nav: 'Menu', k_form: 'Form', k_table: 'Table', k_any: 'Element',
  inPage: p => `on page ${p}`, selectedDesc: 'The selected element', near: x => `near "${x}"`, inFile: f => `in ${f}`,
});
// Arabic (2026-11-22, translated and independently reviewed)
Object.assign(T.ar, {
  attachImage: "إرفاق صورة أو لقطة شاشة",
  attachedImage: "صورة مرفقة",
  removeImage: "إزالة الصورة",
  imgType: "يمكنكم إرفاق صور PNG أو JPEG أو WebP فقط.",
  imgTooBig: "الصورة كبيرة جدًا حتى بعد تصغيرها (بحد أقصى 3MB).",
  imgMax: "يمكنكم إرفاق حتى {n} صورة في الرسالة الواحدة.",
  imgUploadFailed: "لم تُرفع الصورة رقم {i} من {n}. {why} لم تضِع أي صورة: أرسلوا مرة أخرى للمحاولة، أو احذفوا التي لم تُرفع.",
  imgFailed: "لم تُرفع", imgSent: "رُفعت",
  imgUploading: "جارٍ رفع الصورة {i} من {n}…",
  editTitle: "تعديل",
  hideEditor: "إغلاق التعديل",
  showEditor: "تعديل",
  resizeEditor: "اسحبوا لتغيير عرض لوحة التعديل",
  pickElement: "اختيار عنصر لتعديله",
  picking: "وضع الاختيار: انقروا على الجزء الذي تريدون تغييره (أو المسوه). Esc للإلغاء.",
  stopPicking: "إنهاء الاختيار",
  inspectorMissing: "الاختيار المباشر في المعاينة غير متاح هنا بعد. أرفقوا لقطة شاشة وضعوا علامة عليها، أو صِفوا ما تريدون بالكلمات.",
  edPick: "1. ماذا تريدون أن تغيّروا؟",
  edPickHint: "اضغطوا على \"اختيار عنصر\"، ثم انقروا على الجزء الذي تريدون تغييره في المعاينة. على الهاتف — المسوه.",
  pictureWhere: 'اكتبوا أين توضع كل صورة، مثلًا "هذه الصورة لصفحة الفريق". عدة صور: سطر لكل واحدة.',
  edShot: "أو: لقطة شاشة مع علامة",
  edShotAdd: "إرفاق لقطة شاشة",
  annotTools: "أدوات وضع العلامات",
  annotCanvas: "لقطة الشاشة — اسحبوا لوضع علامة",
  toolRect: "إطار",
  toolDraw: "رسم",
  toolClear: "مسح",
  remove: "إزالة",
  edWhat: "2. ماذا تريدون أن نفعل؟",
  edWhatPh: "مثلًا: أن يصبح أخضر وأكبر",
  edSend: "تنفيذ التغيير",
  selected: "تم الاختيار",
  clearSel: "إلغاء",
  foundAt: "موجود في الكود",
  notFound: "لم أجد هذا العنصر في الكود بشكل مؤكد. يمكنكم أن تَصِفوا بالكلمات ما تريدون تغييره — لن أغيّر عنصرًا بالتخمين.",
  ambiguous: "هذا العنصر يظهر في عدة أماكن. أيّها تقصدون؟",
  noneOfThese: "لا شيء منها — سأَصِف بالكلمات",
  chooseOne: "اختاروا أولًا أيّ مكان تقصدون (أو \"لا شيء منها\").",
  needWhat: "اكتبوا باختصار ما تريدون تغييره.",
  needVersion: "لا توجد نسخة لتغييرها بعد. ابنوا المنتج أولًا.",
  changeRunning: "هناك تغيير قيد التنفيذ بالفعل. انتظروا حتى ينتهي.",
  edQueued: "تم إرسال التغيير. نبني نسخة مقترحة ونُجري الفحوصات…",
  edReview: "اجتازت النسخة المقترحة الفحوصات. هل توافقون عليها؟",
  edAccepted: "تمت الموافقة على التغيير وحُفظ كنسخة جديدة.",
  edFailed: "لم ينجح التغيير: ",
  compare: "مقارنة قبل / بعد",
  compareOff: "إغلاق المقارنة",
  undo: "التراجع عن التغيير",
  undoConfirm: "هل تريدون العودة إلى النسخة التي سبقت التغيير؟ ستُنشأ نسخة جديدة مطابقة لها.",
  undone: "عدنا إلى النسخة التي سبقت التغيير.",
  before: "قبل",
  after: "بعد",
  cmpStarting: "جارٍ تشغيل معاينة النسخة السابقة…",
  paneChat: "المحادثة",
  panePreview: "المعاينة",
  paneEdit: "تعديل",
  shotNote: "تُحفظ لقطة الشاشة في المشروع وتُرسَل مع التغيير كسياق (من دون تحليل تلقائي للصورة).",
  k_button: "زر",
  k_a: "رابط",
  k_input: "حقل",
  k_textarea: "حقل نصّي",
  k_select: "قائمة",
  k_img: "صورة",
  k_h: "عنوان",
  k_p: "فقرة",
  k_li: "بند في قائمة",
  k_label: "تسمية",
  k_nav: "قائمة التنقّل",
  k_form: "استمارة",
  k_table: "جدول",
  k_any: "عنصر",
  inPage: p => `في الصفحة ${p}`,
  selectedDesc: "العنصر المختار",
  near: x => `بالقرب من "${x}"`,
  inFile: f => `في الملف ${f}`,
});
// plain words on the preview screen (the owner, 2026-11-22; app.js "For everyone")
Object.assign(T.he, { pickElement: 'בחירת חלק לשינוי', edPickHint: 'לחצו "בחירת חלק לשינוי" ואז על החלק שתרצו לשנות. בטלפון — הקישו עליו.' });
Object.assign(T.en, { pickElement: 'Pick a part to change', edPickHint: 'Press "Pick a part to change", then click the part you want to change. On a phone, tap it.' });
Object.assign(T.ar, { pickElement: 'اختيار جزء لتغييره', edPickHint: 'اضغطوا "اختيار جزء لتغييره" ثم على الجزء الذي تريدون تغييره. على الهاتف — المسوه.' });

// The customer's PDF and video (2026-12-28): shown only to an account the server says may use them (S.me.customer_files).
Object.assign(T.he, {
  cfAttach: 'צירוף תמונה, PDF או סרטון', cfNeedProject: 'כתבו קודם מה לבנות, ואז צרפו את הקובץ.', cfUploading: 'מעלה', cfCancel: 'ביטול', cfDelete: 'מחיקה',
  cfLink: 'כפתור להורדת הקובץ באתר', cfLinkBig: 'לכפתור הורדה הקובץ צריך להיות עד 1.5MB.', cfRead: 'להכניס לאתר את הטקסט מהקובץ', cfCheck: 'זה מה שקראנו מהקובץ. בדקו ותקנו לפני האישור.',
  cfScan: 'ה-PDF הזה הוא סריקה בלי טקסט. לא ניחשנו מה כתוב בו.', cfShow: 'להציג את הסרטון באתר עם נגן', cfWhere: 'איפה באתר?', cfEnd: 'בסוף העמוד', cfTop: 'בתחילת העמוד',
  cfSection: 'באזור בשם…', cfSectionName: 'שם האזור, למשל: תפריט', cfApprove: 'אישור', cfSaved: 'נשמר. הקובץ ייכנס לאתר כשתבנו אותו.', cfNotYet: 'האתר עוד לא מציג את מה שבחרתם.', cfApply: 'להכניס לאתר עכשיו', cfTakeOut: 'להוריד מהאתר עכשיו', cfApplyNote: 'בלי בינה מלאכותית ובלי חיוב: נוצרת גרסה חדשה, ואתם מאשרים או דוחים אותה.', cfShown: 'נשמר. האתר כבר מציג את זה.', cfApplyText: 'עדכון הקבצים באתר', cfNotes: 'בקובץ יש הערות שנכתבו מעליו. הן נשארות בקובץ להורדה אבל לא בטקסט שקראנו. בדקו:', cfLayers: 'בקובץ יש שכבות מוסתרות. הן נשארות מוסתרות ולא נקראו. בדקו שהטקסט נכון.',
  cfErr: { unsupported_type: 'אפשר לצרף PDF, ‏MP4 או MOV.', webm_not_supported: 'סרטון WebM עדיין לא נתמך. שמרו אותו כ-MP4.', too_large: 'הקובץ גדול מדי (PDF עד 8MB, סרטון עד 40MB).',
    pdf_unavailable: 'השרת לא יכול לבדוק קובצי PDF כרגע. נסו שוב מאוחר יותר.', video_too_large_picture: 'סרטון באיכות עד 4K. ייצאו אותו קטן יותר.',
    encrypted: 'ה-PDF מוגן בסיסמה. שמרו אותו בלי סיסמה.', too_many_pages: 'PDF של עד 30 עמודים.', active_content: 'ב-PDF יש קוד או קבצים מוטמעים שלא הצלחנו להסיר.', unreadable_pdf: 'לא הצלחנו לקרוא את ה-PDF.',
    unreadable_video: 'לא הצלחנו לקרוא את הסרטון.', video_too_long: 'סרטון של עד 60 שניות.', video_no_length: 'אורך הסרטון לא רשום בקובץ. שמרו אותו מחדש כ-MP4.', video_location: 'לא הצלחנו להסיר את המיקום מהסרטון.',
    too_many: 'אפשר לשמור עד 10 קבצים בפרויקט. מחקו אחד.', too_many_links: 'באתר אפשר להציע להורדה עד 2 קבצים.', link_too_large: 'לכפתור הורדה הקובץ צריך להיות עד 1.5MB.', text_too_long: 'הטקסט ארוך מדי (עד 6,000 תווים).', no_text: 'אין בקובץ טקסט שאפשר לקרוא.', files_for_websites: 'קובצי PDF וסרטון אפשר לצרף לאתרים בלבד.' },
  cfFailed: 'ההעלאה לא הצליחה. נסו שוב.',
  cfSkipped: { no_page: 'בבנייה האחרונה הקובץ לא נכנס לאתר: אין בו עמוד שאפשר להוסיף אליו.', server: 'בבנייה האחרונה הקובץ לא נכנס לאתר: סוג האתר הזה עדיין לא מגיש קבצים.', too_heavy: 'בבנייה האחרונה הקובץ לא נכנס: הקבצים יחד כבדים מדי. מחקו אחד.', unreadable: 'בבנייה האחרונה לא הצלחנו להוסיף את הקובץ.' },
});
Object.assign(T.en, {
  cfAttach: 'Attach a picture, PDF or video', cfNeedProject: 'First write what to build, then attach the file.', cfUploading: 'Uploading', cfCancel: 'Cancel', cfDelete: 'Delete',
  cfLink: 'A download button on the site', cfLinkBig: 'For a download button the file must be under 1.5 MB.', cfRead: 'Put the text of the file on the site', cfCheck: 'This is what we read from the file. Check and correct it before approving.',
  cfScan: 'This PDF is a scan without text. We did not guess what it says.', cfShow: 'Show the video on the site with a player', cfWhere: 'Where on the site?', cfEnd: 'At the end of the page', cfTop: 'At the top of the page',
  cfSection: 'In the section named…', cfSectionName: 'Section name, for example: menu', cfApprove: 'Approve', cfSaved: 'Saved. The file goes into the site when you build it.', cfNotYet: 'The site does not show what you chose yet.', cfApply: 'Put it in the site now', cfTakeOut: 'Take it off the site now', cfApplyNote: 'No AI and no charge: you get a new version to accept or reject.', cfShown: 'Saved. The site already shows this.', cfApplyText: 'Update the files on the site', cfNotes: 'This file has notes written on top of it. They stay in the downloaded file but are not in the text we read. Check:', cfLayers: 'This file has hidden layers. They stay hidden and were not read. Check that the text is right.',
  cfErr: { unsupported_type: 'You can attach PDF, MP4 or MOV.', webm_not_supported: 'WebM videos are not supported yet. Save it as MP4.', too_large: 'The file is too large (PDF up to 8 MB, video up to 40 MB).',
    pdf_unavailable: 'The server cannot check PDF files right now. Try again later.', video_too_large_picture: 'Videos up to 4K. Export it smaller.',
    encrypted: 'The PDF is password protected. Save it without a password.', too_many_pages: 'A PDF of at most 30 pages.', active_content: 'The PDF holds code or attached files we could not remove.', unreadable_pdf: 'We could not read the PDF.',
    unreadable_video: 'We could not read the video.', video_too_long: 'A video of at most 60 seconds.', video_no_length: 'The length is not written in the video. Export it again as MP4.', video_location: 'We could not remove the location from the video.',
    too_many: 'A project keeps at most 10 files. Delete one.', too_many_links: 'A site offers at most 2 files for download.', link_too_large: 'For a download button the file must be under 1.5 MB.', text_too_long: 'The text is too long (6,000 characters at most).', no_text: 'There is no readable text in the file.', files_for_websites: 'PDF and video files can be attached to websites only.' },
  cfFailed: 'The upload did not succeed. Try again.',
  cfSkipped: { no_page: 'The last build did not add this file: the site has no page to add it to.', server: 'The last build did not add this file: this kind of site cannot serve files yet.', too_heavy: 'The last build left this file out: the files are too heavy together. Delete one.', unreadable: 'The last build could not add this file.' },
});
Object.assign(T.ar, {
  cfAttach: 'إرفاق صورة أو ملف PDF أو فيديو', cfNeedProject: 'اكتبوا أولًا ما تريدون بناءه، ثم أرفقوا الملف.', cfUploading: 'جارٍ الرفع', cfCancel: 'إلغاء', cfDelete: 'حذف',
  cfLink: 'زر لتنزيل الملف في الموقع', cfLinkBig: 'لزر التنزيل يجب أن يكون الملف أقل من 1.5MB.', cfRead: 'إدخال نص الملف في الموقع', cfCheck: 'هذا ما قرأناه من الملف. راجعوه وصحّحوه قبل الموافقة.',
  cfScan: 'ملف PDF هذا صورة ممسوحة بلا نص. لم نخمّن ما فيه.', cfShow: 'عرض الفيديو في الموقع مع مشغّل', cfWhere: 'أين في الموقع؟', cfEnd: 'في آخر الصفحة', cfTop: 'في أول الصفحة',
  cfSection: 'في القسم المسمّى…', cfSectionName: 'اسم القسم، مثلًا: قائمة الطعام', cfApprove: 'موافقة', cfSaved: 'تم الحفظ. سيدخل الملف إلى الموقع عند بنائه.', cfNotYet: 'الموقع لا يعرض بعد ما اخترتم.', cfApply: 'إدخاله إلى الموقع الآن', cfTakeOut: 'إزالته من الموقع الآن', cfApplyNote: 'بدون ذكاء اصطناعي وبدون تكلفة: تحصلون على نسخة جديدة للموافقة أو الرفض.', cfShown: 'تم الحفظ. الموقع يعرض هذا بالفعل.', cfApplyText: 'تحديث الملفات في الموقع', cfNotes: 'في الملف ملاحظات مكتوبة فوقه. تبقى في ملف التنزيل لكنها ليست في النص الذي قرأناه. تحققوا:', cfLayers: 'في الملف طبقات مخفية. تبقى مخفية ولم نقرأها. تأكدوا أن النص صحيح.',
  cfErr: { unsupported_type: 'يمكنكم إرفاق PDF أو MP4 أو MOV.', webm_not_supported: 'فيديو WebM غير مدعوم بعد. احفظوه بصيغة MP4.', too_large: 'الملف كبير جدًا (PDF حتى 8MB، فيديو حتى 40MB).',
    pdf_unavailable: 'لا يستطيع الخادم فحص ملفات PDF الآن. حاولوا لاحقًا.', video_too_large_picture: 'فيديو بدقة حتى 4K. صدّروه بحجم أصغر.',
    encrypted: 'ملف PDF محمي بكلمة مرور. احفظوه بدونها.', too_many_pages: 'ملف PDF حتى 30 صفحة.', active_content: 'في الملف شيفرة أو ملفات مضمّنة لم نستطع إزالتها.', unreadable_pdf: 'لم نستطع قراءة ملف PDF.',
    unreadable_video: 'لم نستطع قراءة الفيديو.', video_too_long: 'فيديو حتى 60 ثانية.', video_no_length: 'مدة الفيديو غير مسجّلة فيه. صدّروه من جديد بصيغة MP4.', video_location: 'لم نستطع إزالة الموقع الجغرافي من الفيديو.',
    too_many: 'يحفظ المشروع حتى 10 ملفات. احذفوا واحدًا.', too_many_links: 'يعرض الموقع حتى ملفين للتنزيل.', link_too_large: 'لزر التنزيل يجب أن يكون الملف أقل من 1.5MB.', text_too_long: 'النص طويل جدًا (حتى 6,000 حرف).', no_text: 'لا يوجد في الملف نص يمكن قراءته.', files_for_websites: 'يمكن إرفاق ملفات PDF والفيديو بالمواقع فقط.' },
  cfFailed: 'لم ينجح الرفع. حاولوا مرة أخرى.',
  cfSkipped: { no_page: 'لم يُضف البناء الأخير هذا الملف: لا توجد في الموقع صفحة لإضافته إليها.', server: 'لم يُضف البناء الأخير هذا الملف: هذا النوع من المواقع لا يقدّم الملفات بعد.', too_heavy: 'لم يُضف البناء الأخير هذا الملف: الملفات معًا ثقيلة جدًا. احذفوا واحدًا.', unreadable: 'لم يستطع البناء الأخير إضافة هذا الملف.' },
});

const VE = (() => {
  const MAX_BYTES = 3 * 1024 * 1024, MAX_SIDE = 2000;
  // How many pictures one message takes is the server's number (attachments.MAX_PER_MESSAGE, sent by /api/v28/me): one
  // source. Without it (not signed in yet) nothing is capped here and the server refuses past its own limit, by name.
  const maxImages = () => (S.me && S.me.max_images_per_message) || Infinity;
  const TYPES = ['image/png', 'image/jpeg', 'image/webp'];
  const st = { pending: [], inspecting: false, ready: false, origin: null, selection: null, located: null, chosen: null,
               describe: false, shot: null, tool: 'rect', pane: 'chat', compare: false, lastStatus: null, timer: null };
  const ws = () => $('workspaceView');
  const mobile = () => matchMedia('(max-width:900px)').matches;

  /* ---------- images (chat + screenshot) ---------- */
  function loadImage(blob) {
    return new Promise((resolve, reject) => {
      const url = URL.createObjectURL(blob); const img = new Image();
      img.onload = () => resolve({ img, url }); img.onerror = () => { URL.revokeObjectURL(url); reject(new Error(t('imgType'))); };
      img.src = url;
    });
  }
  function toBlob(canvas, type, q) { return new Promise(r => canvas.toBlob(r, type, q)); }
  // Photos are always re-encoded: that drops camera metadata (location) and
  // keeps uploads small; small PNG screenshots are kept as they are.
  async function prepare(file) {
    if (!TYPES.includes(file.type)) throw new Error(t('imgType'));
    const { img, url } = await loadImage(file);
    let w = img.naturalWidth, h0 = img.naturalHeight;
    const keep = file.type === 'image/png' && file.size <= 2.5 * 1024 * 1024 && Math.max(w, h0) <= 2400;
    if (keep) return { blob: file, url, w, h: h0, img };
    const scale = Math.min(1, MAX_SIDE / Math.max(w, h0));
    const c = document.createElement('canvas'); c.width = Math.round(w * scale); c.height = Math.round(h0 * scale);
    c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
    let blob = await toBlob(c, 'image/jpeg', 0.85);
    if (blob && blob.size > MAX_BYTES) blob = await toBlob(c, 'image/jpeg', 0.6);
    if (!blob || blob.size > MAX_BYTES) { URL.revokeObjectURL(url); throw new Error(t('imgTooBig')); }
    URL.revokeObjectURL(url);
    const small = await loadImage(blob);
    return { blob, url: small.url, w: c.width, h: c.height, img: small.img };
  }
  function b64(blob) {
    return new Promise((resolve, reject) => {
      const r = new FileReader(); r.onload = () => resolve(String(r.result).split(',', 2)[1]); r.onerror = reject; r.readAsDataURL(blob);
    });
  }
  async function upload(blob, kind, annotation) {
    return api(`/api/v28/projects/${pid()}/attachments`, { method: 'POST', body: { kind, data_base64: await b64(blob), annotation: annotation || null } });
  }
  /* ---------- the customer's PDF and video (S.me.customer_files only) ---------- */
  const PICTURES = 'image/png,image/jpeg,image/webp';
  const filesOn = () => Boolean(S.me && S.me.customer_files) && !(st.noFiles && st.noFiles === S.projectId);
  const isOther = f => /\.(pdf|mp4|m4v|mov|webm)$/i.test(f.name || '') || /^(application\/pdf|video\/)/.test(f.type || '');
  const filesUrl = (project, rest = '') => `/api/v28/projects/${project}/files${rest}`;
  const fileError = e => (e && e.detail && t('cfErr')[e.detail.error]) || (e && e.status === 0 ? explain(e) : t('cfFailed'));
  function fileList() {
    let box = $('fileCards');
    if (!box) { box = h('div', { class: 'fileCards', id: 'fileCards', 'aria-live': 'polite' }); $('attachTray').before(box); }
    return box;
  }
  async function sendPart(url, blob, signal) {
    let res;
    try { res = await fetch(url, { method: 'PUT', credentials: 'same-origin', headers: { 'Content-Type': 'application/octet-stream' }, body: blob, signal }); }
    catch (e) { throw e.name === 'AbortError' ? e : new ApiError(0, t('errNet')); }
    if (!res.ok) { const data = await res.json().catch(() => null); throw new ApiError(res.status, data && data.detail); }
  }
  // What the server would refuse anyway is said before a byte is sent (the server's limits: customer_files).
  const MAX_UPLOAD = { pdf: 8 * 1024 * 1024, video: 40 * 1024 * 1024 }, MAX_SECONDS = 60;
  function videoSeconds(file) {                 // null when this browser cannot read it: the server decides
    return new Promise(resolve => {
      const url = URL.createObjectURL(file), v = document.createElement('video');
      const done = n => { clearTimeout(timer); URL.revokeObjectURL(url); resolve(Number.isFinite(n) ? n : null); };
      const timer = setTimeout(() => done(null), 4000);
      v.preload = 'metadata'; v.onloadedmetadata = () => done(v.duration); v.onerror = () => done(null); v.src = url;
    });
  }
  async function refusal(file) {
    if (/\.webm$/i.test(file.name || '') || file.type === 'video/webm') return 'webm_not_supported';
    const pdf = /\.pdf$/i.test(file.name || '') || file.type === 'application/pdf';
    if (file.size > MAX_UPLOAD[pdf ? 'pdf' : 'video']) return 'too_large';
    if (!pdf && (await videoSeconds(file)) > MAX_SECONDS) return 'video_too_long';
    return null;
  }
  async function uploadFile(file) {
    const project = pid(), stop = new AbortController();
    const bar = h('progress', { max: 100, value: 0, 'aria-label': `${t('cfUploading')} ${file.name}` });
    const said = h('p', { class: 'msg', role: 'status' });
    let id = null;
    const card = h('section', { class: 'fileCard' }, h('strong', { dir: 'auto' }, file.name), bar, said,
      h('button', { type: 'button', class: 'ghost', onclick: async () => {
        stop.abort(); card.remove();
        if (id) await api(filesUrl(project, `/${id}`), { method: 'DELETE' }).catch(() => {});
      } }, t('cfCancel')));
    fileList().append(card);
    try {
      const why = await refusal(file);
      if (stop.signal.aborted) return;
      if (why) throw new ApiError(422, { error: why });
      const made = await api(filesUrl(project), { method: 'POST', body: { name: file.name.slice(-200), size: file.size } });
      id = made.id;
      for (let n = 0; n < made.parts; n++) {
        if (stop.signal.aborted) return;
        await sendPart(filesUrl(project, `/${id}/parts/${n}`), file.slice(n * made.part_bytes, (n + 1) * made.part_bytes), stop.signal);
        bar.value = Math.round(95 * (n + 1) / made.parts);
      }
      const done = await api(filesUrl(project, `/${id}/complete`), { method: 'POST' });
      if (stop.signal.aborted) await api(filesUrl(project, `/${id}`), { method: 'DELETE' }).catch(() => {});   // cancelled while checked
      if (!stop.signal.aborted && project === pid()) card.replaceWith(fileCard(project, done)); else card.remove();
    } catch (e) {
      if (stop.signal.aborted) return;
      bar.remove(); said.className = 'msg err'; said.textContent = fileError(e);
      if (id) await api(filesUrl(project, `/${id}`), { method: 'DELETE' }).catch(() => {});
    }
  }
  // Does the current version show what was chosen? When not, one button puts it there: by code, free, a new version.
  async function refreshSite(project, said) {
    const vid = currentVersionId();
    st.siteOf = vid;
    const got = vid ? await api(filesUrl(project, `?version_id=${encodeURIComponent(vid)}`)) : null;
    if (project !== pid() || st.siteOf !== vid) return;
    for (const f of got ? got.files : []) {         // why the last build left a file out: said as soon as it is known
      const msg = f.skipped && document.querySelector(`.fileCard[data-file="${f.id}"] > p[role="status"]`);
      if (msg) sayLeftOut(msg, f.skipped);
    }
    if ($('fileSite')) $('fileSite').remove();
    if (said) { said.className = 'hint'; said.textContent = !vid ? t('cfSaved') : got.site_outdated ? '' : t('cfShown'); }
    if (!got || !got.site_outdated) return;
    const chosen = got.files.some(f => f.state === 'ready' && Object.keys(f.use || {}).length);
    const note = h('p', { class: 'msg', role: 'status' });
    const bar = h('section', { class: 'fileCard', id: 'fileSite' }, h('p', {}, t('cfNotYet')),
      h('div', { class: 'fileButtons' }, h('button', { type: 'button', onclick: async () => {
        note.className = 'msg'; note.textContent = '';
        if (modActive()) { note.textContent = t('changeRunning'); return; }
        try {
          const d = await api(`/api/v28/projects/${project}/versions/${encodeURIComponent(vid)}/modifications`,
            { method: 'POST', body: { followup: t('cfApplyText'), customer_files: true } });
          bar.remove();
          S.mod = { id: d.modification_id, status: 'QUEUED', source_version_id: vid }; renderMod(); pollMod();
        } catch (e) { note.className = 'msg err'; note.textContent = explain(e); }
      } }, chosen ? t('cfApply') : t('cfTakeOut'))), h('p', { class: 'hint' }, t('cfApplyNote')), note);
    fileList().prepend(bar);
  }
  function sayLeftOut(said, reason) {
    said.className = 'msg err left-out'; said.textContent = t('cfSkipped')[reason] || t('cfSkipped').unreadable;
  }
  function fileCard(project, f) {
    const used = f.use || {}, video = f.kind === 'video', scan = !video && !(f.info && f.info.has_text);
    const check = (on, label, off) => { const box = h('input', { type: 'checkbox' }); box.checked = on; box.disabled = Boolean(off); return { box, el: h('label', { class: 'fileChoice' }, box, ' ' + label) }; };
    const big = !video && f.size > 1.5 * 1024 * 1024;
    const show = check(Boolean(used.show), t('cfShow')), link = check(Boolean(used.link), t('cfLink'), big), read = check(Boolean(used.read), t('cfRead'), scan);
    const text = h('textarea', { rows: 6, maxlength: 6000, dir: 'auto', 'aria-label': t('cfCheck') });
    text.value = used.read || f.text || '';
    const reading = h('div', { class: 'fileRead' }, h('p', { class: 'hint' }, t('cfCheck')), text);
    reading.hidden = !read.box.checked;
    read.box.addEventListener('change', () => { reading.hidden = !read.box.checked; });
    const where = h('select', { 'aria-label': t('cfWhere') }, h('option', { value: 'end' }, t('cfEnd')), h('option', { value: 'top' }, t('cfTop')), h('option', { value: 'section' }, t('cfSection')));
    const name = h('input', { type: 'text', maxlength: 40, placeholder: t('cfSectionName'), 'aria-label': t('cfSectionName'), dir: 'auto' });
    const named = f.place && !['end', 'top'].includes(f.place);
    where.value = named ? 'section' : (f.place || 'end'); name.value = named ? f.place : ''; name.hidden = !named;
    where.addEventListener('change', () => { name.hidden = where.value !== 'section'; });
    const said = h('p', { class: 'msg', role: 'status' });
    if (f.skipped) sayLeftOut(said, f.skipped);
    const warned = (f.info && f.info.warnings) || [];
    const card = h('section', { class: 'fileCard', 'data-file': f.id }, h('strong', { dir: 'auto' }, `${video ? '🎬' : '📄'} ${f.name}`),
      warned.includes('notes') ? h('p', { class: 'msg err', dir: 'auto' }, `${t('cfNotes')} ${f.info.notes.join(' · ')}`) : null,
      warned.includes('hidden_layers') ? h('p', { class: 'msg err' }, t('cfLayers')) : null,
      video ? show.el : h('div', {}, link.el, big ? h('p', { class: 'hint' }, t('cfLinkBig')) : null, read.el, scan ? h('p', { class: 'hint' }, t('cfScan')) : null, reading),
      h('label', { class: 'fileChoice' }, t('cfWhere') + ' ', where), name,
      h('div', { class: 'fileButtons' },
        h('button', { type: 'button', onclick: async () => {
          said.className = 'msg'; said.textContent = '';
          try {
            await api(filesUrl(project, `/${f.id}/use`), { method: 'PUT', body: { link: link.box.checked, show: show.box.checked,
              text: read.box.checked ? text.value : '', place: where.value === 'section' ? name.value : where.value } });
            await refreshSite(project, said);
          } catch (e) { said.className = 'msg err'; said.textContent = fileError(e); }
        } }, t('cfApprove')),
        h('button', { type: 'button', class: 'ghost', onclick: async () => {
          try { await api(filesUrl(project, `/${f.id}`), { method: 'DELETE' }); card.remove(); await refreshSite(project); }
          catch (e) { said.className = 'msg err'; said.textContent = fileError(e); }
        } }, t('cfDelete'))), said);
    return card;
  }
  async function showFiles() {
    const project = filesOn() && S.projectId ? pid() : '';
    if (st.filesOf === project) {                       // another version is current: is the choice in it?
      if (project && st.siteOf !== currentVersionId()) await refreshSite(project).catch(() => { st.siteOf = null; });
      return;
    }
    st.filesOf = project;
    if ($('fileCards')) $('fileCards').replaceChildren();
    if (!project) return;
    try {
      const got = await api(filesUrl(project));
      if (st.filesOf !== project) return;
      for (const f of got.files) if (f.state === 'ready') fileList().append(fileCard(project, f));
      if (got.files.length) await refreshSite(project);
    } catch (e) {
      if (e.detail && e.detail.error === 'files_for_websites') { st.noFiles = S.projectId; return; }   // a game: as without files
      st.filesOf = null; $('composerMsg').textContent = fileError(e);
    }
  }
  async function addFiles(files) {
    if (filesOn()) {
      const others = [...files].filter(isOther);
      files = [...files].filter(f => !isOther(f));
      if (others.length && !S.projectId) $('composerMsg').textContent = t('cfNeedProject');
      else { if (others.length) await showFiles(); if (filesOn()) others.forEach(uploadFile); else files = [...files, ...others]; }
      if (!files.length) return;
    }
    const visit = st.visit;
    $('composerMsg').textContent = '';
    for (const f of files) {
      if (st.pending.length >= maxImages()) { $('composerMsg').textContent = t('imgMax').replace('{n}', maxImages()); break; }
      try {
        const p = await prepare(f);           // the list is read after the wait: a message sent meanwhile replaced it
        if (st.visit !== visit) { URL.revokeObjectURL(p.url); return; }      // it was chosen in another project
        st.pending.push(p);
      } catch (e) { $('composerMsg').textContent = e.message; }
    }
    renderTray();
  }
  function renderTray() {
    const tray = $('attachTray'); tray.hidden = !st.pending.length;
    tray.replaceChildren(...st.pending.map((p, i) => h('figure', {},
      h('img', { src: p.url, alt: t('attachedImage') }),
      h('button', { type: 'button', 'aria-label': t('removeImage'), title: t('removeImage'), onclick: () => {
        URL.revokeObjectURL(p.url); st.pending.splice(i, 1); renderTray(); } }, '✕'),
      h('figcaption', {}, p.failed ? t('imgFailed') : p.uploadedId ? `✓ ${t('imgSent')}` : `${Math.max(1, Math.round(p.blob.size / 1024))}KB`))));
    if (st.pending.length && S.me && S.me.own_pictures)            // own_pictures: say where each one goes
      tray.append(h('p', { class: 'hint', dir: 'auto', style: 'flex-basis:100%;margin:0' }, t('pictureWhere')));
  }
  // One picture at a time, with its number said. A picture that fails is marked and the others still go up; nothing is
  // sent until all of them are up, so a group ("these ten are from Taiwan") never arrives short without being said.
  async function uploadPending() {
    const ids = [], failed = [], visit = st.visit, total = st.pending.length;
    let at = 0, why = '';
    for (const p of [...st.pending]) {
      at += 1;
      if (!st.pending.includes(p)) continue;                  // removed by the customer while another one went up
      $('composerMsg').textContent = t('imgUploading').replace('{i}', at).replace('{n}', total);
      // Retain successful uploads across a failed send/partial upload retry.
      if(p.uploadedProject !== S.projectId){p.uploadedId=null;p.uploadedProject=S.projectId;}
      p.failed = false;
      try { if(!p.uploadedId)p.uploadedId=(await upload(p.blob,'image')).id; }
      catch (err) { p.failed = true; failed.push(at); why = explain(err); renderTray(); continue; }
      renderTray();
      if (st.pending.includes(p)) ids.push(p.uploadedId);
    }
    $('composerMsg').textContent = '';
    if (failed.length && st.visit === visit) throw new Error(t('imgUploadFailed').replace('{i}', failed.join(', ')).replace('{n}', total).replace('{why}', why));
    return st.visit === visit ? ids : null;      // null: the customer left the project meanwhile, and its pictures were cleared
  }
  // `sent`: the ids that went with a message; a picture attached while it was answered belongs to the next one and stays (2026-12-25)
  function clearPending(sent) {
    if (!sent) st.visit = (st.visit || 0) + 1;
    const gone = st.pending.filter(p => !sent || sent.includes(p.uploadedId));
    gone.forEach(p => URL.revokeObjectURL(p.url));
    st.pending = st.pending.filter(p => !gone.includes(p)); renderTray();
  }

  /* ---------- preview inspector (postMessage, origin-checked both ways) ---------- */
  function previewOrigin() {
    try { return S.preview && S.preview.preview_url ? new URL(S.preview.preview_url).origin : null; } catch { return null; }
  }
  function hello() {
    const f = $('previewFrame'); st.origin = previewOrigin();
    if (!st.origin || !f.contentWindow) return;
    try { f.contentWindow.postMessage({ type: '148ai:hello' }, st.origin); } catch { /* frame not ready */ }
  }
  function onMessage(ev) {
    const f = $('previewFrame');
    if (!st.origin || ev.origin !== st.origin || ev.source !== f.contentWindow) return;
    const d = ev.data || {};
    if (d.type === '148ai:ready') { st.ready = true; render(); }
    if (d.type === '148ai:selection' && d.selection) { setInspect(false); onSelection(d.selection); }
    if (d.type === '148ai:cancel') setInspect(false);
  }
  function setInspect(on, retried) {
    const f = $('previewFrame');
    if (on && !st.ready && !retried) {   // the inspector answers "hello" once its script has loaded
      hello(); setTimeout(() => setInspect(true, true), 900); return;
    }
    st.inspecting = Boolean(on) && st.ready;
    if (st.origin && f.contentWindow) try { f.contentWindow.postMessage({ type: '148ai:inspect', enabled: st.inspecting }, st.origin); } catch { /* */ }
    const bar = $('inspectBar');
    if (on && !st.ready) {
      bar.hidden = false; bar.className = 'inspectBar warn'; bar.replaceChildren(h('span', {}, t('inspectorMissing')));
      setPane('preview');   // review F4 (2026-11-22): the warning lives in the preview; from the edit pane it was never seen
    } else if (st.inspecting) {
      bar.hidden = false; bar.className = 'inspectBar';
      bar.replaceChildren(h('span', {}, t('picking')), h('button', { type: 'button', class: 'ghost', onclick: () => setInspect(false) }, t('stopPicking')));
      setPane('preview');
    } else bar.hidden = true;
    render();
  }
  const KIND = { button: 'k_button', a: 'k_a', input: 'k_input', textarea: 'k_textarea', select: 'k_select', img: 'k_img',
    h1: 'k_h', h2: 'k_h', h3: 'k_h', h4: 'k_h', h5: 'k_h', h6: 'k_h', p: 'k_p', li: 'k_li', label: 'k_label', nav: 'k_nav', form: 'k_form', table: 'k_table' };
  const friendly = s => {
    const name = s.text || (s.attrs && (s.attrs['aria-label'] || s.attrs.placeholder || s.attrs.alt || s.attrs.name)) || '';
    return `${t(KIND[s.tag] || 'k_any')}${name ? ` "${name.slice(0, 60)}"` : ''}`;
  };
  async function onSelection(sel) {
    st.selection = sel; st.located = null; st.chosen = null; st.describe = false; $('edMsg').textContent = '';
    setPane('edit');
    render();
    const vid = currentVersionId(); if (!vid) return;
    try {
      st.located = await api(`/api/v28/projects/${pid()}/versions/${encodeURIComponent(vid)}/visual-edit/locate`, { method: 'POST', body: { selection: sel } });
    } catch (e) { st.located = { status: 'ERROR', error: explain(e), candidates: [] }; }
    render();
    $('edInstruction').focus();
  }

  /* ---------- screenshot + marking (rectangles / free drawing) ---------- */
  const canvas = () => $('annotCanvas');
  function drawShot() {
    const sh = st.shot; const c = canvas(); if (!sh) return;
    c.width = sh.w; c.height = sh.h;
    const g = c.getContext('2d'); g.drawImage(sh.img, 0, 0, sh.w, sh.h);
    const lw = Math.max(3, Math.round(sh.w / 300));
    g.lineWidth = lw; g.strokeStyle = '#E5484D'; g.lineJoin = g.lineCap = 'round';
    for (const r of sh.regions) g.strokeRect(r.x, r.y, r.w, r.h);
    for (const p of sh.paths) { g.beginPath(); p.forEach((pt, i) => i ? g.lineTo(pt.x, pt.y) : g.moveTo(pt.x, pt.y)); g.stroke(); }
  }
  function toImage(ev) {
    const c = canvas(); const r = c.getBoundingClientRect();
    return { x: Math.max(0, Math.min(st.shot.w, (ev.clientX - r.left) * st.shot.w / r.width)),
             y: Math.max(0, Math.min(st.shot.h, (ev.clientY - r.top) * st.shot.h / r.height)) };
  }
  function wireCanvas() {
    const c = canvas(); let start = null, path = null;
    c.addEventListener('pointerdown', ev => {
      if (!st.shot) return; c.setPointerCapture(ev.pointerId); const p = toImage(ev);
      if (st.tool === 'rect') start = p; else { path = [p]; st.shot.paths.push(path); }
    });
    c.addEventListener('pointermove', ev => {
      if (!st.shot) return; const p = toImage(ev);
      if (path) { path.push(p); drawShot(); }
      else if (start) { drawShot(); const g = c.getContext('2d'); g.setLineDash([8, 6]); g.strokeRect(start.x, start.y, p.x - start.x, p.y - start.y); g.setLineDash([]); }
    });
    c.addEventListener('pointerup', ev => {
      if (!st.shot) return; const p = toImage(ev);
      if (start) {
        const r = { x: Math.round(Math.min(start.x, p.x)), y: Math.round(Math.min(start.y, p.y)),
                    w: Math.round(Math.abs(p.x - start.x)), h: Math.round(Math.abs(p.y - start.y)) };
        if (r.w >= 4 && r.h >= 4 && st.shot.regions.length < 20) st.shot.regions.push(r);
      }
      start = null; path = null; drawShot(); render();
    });
  }
  async function setShot(file) {
    $('edMsg').textContent = '';
    try { const p = await prepare(file); st.shot = { ...p, regions: [], paths: [] }; }
    catch (e) { $('edMsg').textContent = e.message; return; }
    $('annot').hidden = false; drawShot(); render();
  }
  async function shotBlob() {
    drawShot();   // the uploaded picture is what the person sees: image + marks
    return toBlob(canvas(), 'image/png');
  }

  /* ---------- send the change through the existing modification pipeline ---------- */
  async function send() {
    const msg = $('edMsg'); msg.className = 'msg'; msg.textContent = '';
    const text = $('edInstruction').value.trim();
    if (text.length < 3) { msg.textContent = t('needWhat'); return; }
    if (!currentVersionId()) { msg.textContent = t('needVersion'); return; }
    if (modActive()) { msg.textContent = t('changeRunning'); return; }
    const loc = st.located;
    if (st.selection && loc && loc.status === 'AMBIGUOUS' && !st.chosen && !st.describe) { msg.textContent = t('chooseOne'); return; }
    const extra = {};
    let instruction = text;
    if (st.selection && loc && (loc.status === 'UNIQUE' || st.chosen) && !st.describe)
      extra.target = { selection: st.selection, candidate: st.chosen };
    else if (st.selection)   // not located with certainty: describe it, never target a guess
      instruction += `\n(${t('selectedDesc')}: ${friendly(st.selection)}${st.selection.page ? ', ' + t('inPage')(st.selection.page) : ''})`;
    $('edSend').disabled = true;
    try {
      if (st.shot) {
        let blob = await shotBlob();
        if (blob && blob.size > MAX_BYTES) blob = await toBlob(canvas(), 'image/jpeg', 0.85);
        const a = await upload(blob, 'screenshot', { regions: st.shot.regions, strokes: st.shot.paths.length, note: text.slice(0, 500) });
        extra.attachment_ids = [a.id];
      }
      $('followup').value = instruction;
      const sent = await sendModification(extra);
      if (sent && extra.attachment_ids) {   // the marked screenshot went with THIS change
        st.shotSentFor = sent.modification_id; if (st.shot) URL.revokeObjectURL(st.shot.url); st.shot = null; $('annot').hidden = true;
      }
      st.lastStatus = null; watch();
    } catch (e) {
      if (e.status === 409 && e.detail && e.detail.locate) { st.located = { ...e.detail.locate, selection: st.selection }; msg.textContent = t('chooseOne'); }
      else msg.textContent = explain(e);
    } finally { $('edSend').disabled = false; render(); }
  }
  function watch() {
    clearInterval(st.timer);
    st.timer = setInterval(() => { const s = S.mod && S.mod.status; if (s !== st.lastStatus) { st.lastStatus = s; renderResult(); } }, 700);
  }

  /* ---------- before / after + undo (existing previews and rollback) ---------- */
  async function previewFor(versionId) {
    const d = await api(`/api/v28/projects/${pid()}/versions/${encodeURIComponent(versionId)}/previews`, { method: 'POST' });
    const id = d.preview_id || d.id;
    for (let i = 0; i < 90; i++) {
      const p = await api(`/api/v28/projects/${pid()}/previews/${encodeURIComponent(id)}`);
      if (p.status === 'RUNNING') {
        const a = await api(`/api/v28/projects/${pid()}/previews/${encodeURIComponent(id)}/access`, { method: 'POST' });
        return a.url;
      }
      if (['FAILED', 'NOT_PREVIEWABLE', 'EXPIRED', 'STOPPED'].includes(p.status)) throw new Error(p.error_message || p.status);
      await new Promise(r => setTimeout(r, 2000));
    }
    throw new Error('timeout');
  }
  async function toggleCompare() {
    st.compare = !st.compare;
    const stage = $('stage'); stage.classList.toggle('comparing', st.compare);
    $('cmpPane').hidden = !st.compare; $('cmpAfterLabel').hidden = !st.compare;
    if (st.compare) setPane('preview');
    renderResult();
    if (!st.compare || !S.lastChange) return;
    const wait = $('cmpWait'); wait.hidden = false; wait.textContent = t('cmpStarting'); $('compareFrame').hidden = true;
    try { const url = await previewFor(S.lastChange.before); $('compareFrame').src = url; $('compareFrame').hidden = false; wait.hidden = true; }
    catch (e) { wait.textContent = explain(e); }
  }
  async function undo() {
    if (!S.lastChange || !window.confirm(t('undoConfirm'))) return;
    const before = S.lastChange.before;
    try {   // the existing rollback: re-commits the exact stored files of `before` as a new version
      await api(`/api/v28/projects/${pid()}/rollback`, { method: 'POST', body: { target_version_id: before, message: 'undo visual edit' } });
    } catch (e) { $('edMsg').className = 'msg'; $('edMsg').textContent = explain(e); return; }
    await loadVersions();
    if (st.compare) await toggleCompare();
    S.lastChange = null;
    if (currentVersionId()) startPreview(currentVersionId());
    $('edResult').hidden = false; $('edResult').replaceChildren(h('p', { class: 'msg ok' }, t('undone')));
  }

  /* ---------- layout: panes, editor width, mobile tabs ---------- */
  function setPane(p) {
    st.pane = p; ws().dataset.pane = p;
    const selected = p === 'edit' ? 'preview' : p;
    const versions = p === 'versions';
    $('chatCol').setAttribute('aria-labelledby', versions ? 'workspaceTabVersions' : 'workspaceTabChat');
    $('workspaceTabVersions').setAttribute('aria-controls', 'chatCol');
    $('workspaceTabPreview').setAttribute('aria-controls', p === 'edit' ? 'editor' : 'stage');
    if (versions) { S.tab = 'versions'; renderTabs(); }
    else if (S.tab === 'versions') { S.tab = null; renderTabs(); }
    for (const button of document.querySelectorAll('#mobileTabs button[data-pane]')) {
      const active = button.dataset.pane === selected;
      button.setAttribute('aria-selected', String(active));
      button.tabIndex = active ? 0 : -1;
    }
  }
  function setEditWidth(px) {
    const v = Math.max(240, Math.min(480, px));
    document.documentElement.style.setProperty('--edit-w', `${v}px`);
    try { localStorage.setItem('148ai_edit_w', String(v)); } catch { /* convenience only */ }
  }

  /* ---------- rendering ---------- */
  function renderSelection() {
    const box = $('edSelection'); const s = st.selection;
    if (!s) { box.replaceChildren(); return; }
    const kids = [h('div', { class: 'selChip' }, h('span', {}, `${t('selected')}: `), h('b', { dir: 'auto' }, friendly(s)),
      h('button', { type: 'button', class: 'ghost', onclick: () => { st.selection = null; st.located = null; st.chosen = null; render(); } }, t('clearSel')))];
    const loc = st.located;
    if (loc && loc.status === 'UNIQUE') {
      const c = loc.candidates[0];
      kids.push(h('p', { class: 'found' }, `${t('foundAt')}: `, h('code', {}, `${c.file}:${c.line}`)));
    } else if (loc && loc.status === 'AMBIGUOUS') {
      kids.push(h('p', { class: 'hint' }, t('ambiguous')), h('ul', { class: 'cands' },
        ...loc.candidates.map(c => h('li', {}, h('label', {},
          h('input', { type: 'radio', name: 'cand', checked: st.chosen && st.chosen.file === c.file && st.chosen.line === c.line,
            onchange: () => { st.chosen = { file: c.file, line: c.line }; st.describe = false; } }),
          h('span', {}, h('b', {}, c.context ? t('near')(c.context) : t('inFile')(c.page)),
            h('small', { class: 'hint' }, ' · ', t('inFile')(c.page)),
            h('details', { class: 'tech' }, h('summary', {}, t('techDetails')), h('code', { dir: 'ltr' }, `${c.file}:${c.line}`), h('pre', {}, c.snippet)))))),
        h('li', {}, h('label', {}, h('input', { type: 'radio', name: 'cand', checked: st.describe, onchange: () => { st.describe = true; st.chosen = null; } }),
          h('span', {}, t('noneOfThese'))))));
    } else if (loc && (loc.status === 'NOT_FOUND' || loc.status === 'ERROR')) {
      kids.push(h('p', { class: 'hint' }, loc.error || t('notFound')));
    }
    box.replaceChildren(...kids);
  }
  function renderResult() {
    const box = $('edResult'); const m = S.mod;
    const kids = [];
    if (m && m.id && ['QUEUED', 'RUNNING'].includes(m.status)) kids.push(h('p', { class: 'hint' }, t('edQueued')));
    else if (m && m.status === 'READY_FOR_REVIEW') kids.push(h('p', {}, t('edReview')), h('div', { class: 'edResultRow' },
      h('button', { type: 'button', onclick: () => decideMod(true) }, t('accept')),
      h('button', { type: 'button', class: 'secondary', onclick: () => decideMod(false) }, t('reject'))));
    else if (m && ['FAILED', 'ERROR', 'CLARIFICATION_REQUIRED', 'NEEDS_CLARIFICATION', 'CONFLICT'].includes(m.status))
    { const mv = modOutcomeView(m);     // warehouse 70: the customer's words (app.js); the engine's raw text is the owner's
      kids.push(h('p', { class: 'msg' }, t('edFailed') + mv.text));
      if (ownerView() && mv.raw) kids.push(h('p', { class: 'hint' }, `${t('ownerTech')}: ${mv.raw}`)); }
    if (S.lastChange) {
      if (m && m.status === 'ACCEPTED') kids.push(h('p', { class: 'msg ok' }, t('edAccepted')));
      kids.push(h('div', { class: 'edResultRow' },
        h('button', { type: 'button', class: 'secondary', 'aria-pressed': st.compare ? 'true' : 'false', onclick: toggleCompare }, st.compare ? t('compareOff') : t('compare')),
        h('button', { type: 'button', class: 'ghost danger', onclick: undo }, t('undo'))));
    }
    if (m && m.id && st.shotSentFor === m.id) kids.push(h('p', { class: 'hint' }, t('shotNote')));
    box.hidden = !kids.length; box.replaceChildren(...kids);
  }
  function render() {
    if (filesOn()) showFiles();
    if (!$('editor')) return;
    const running = S.preview && S.preview.status === 'RUNNING';
    const canPick = Boolean(running && currentVersionId());
    for (const b of [$('edPickBtn'), $('inspectToggle')]) {
      b.disabled = !canPick; b.setAttribute('aria-pressed', st.inspecting ? 'true' : 'false');
      b.textContent = st.inspecting ? t('stopPicking') : t('pickElement');
    }
    $('edSend').disabled = !currentVersionId();
    renderSelection(); renderResult();
    const eb = $('editorToggle');
    if (eb) eb.setAttribute('aria-expanded', ws().classList.contains('editor-hidden') ? 'false' : 'true');
  }
  function onPreview() {
    const running = S.preview && S.preview.status === 'RUNNING';
    if (!running) { st.ready = false; st.inspecting = false; $('inspectBar').hidden = true; }
    render();
  }
  function onChangeAccepted() { st.lastStatus = null; watch(); renderResult(); }
  function reset() {
    if ($('fileCards')) { $('fileCards').replaceChildren(); st.filesOf = null; }
    if (!S.keepAttachments) clearPending();       // the first message creates its project: its pictures go with it
    clearInterval(st.timer);
    Object.assign(st, { inspecting: false, ready: false, selection: null, located: null, chosen: null, describe: false, shot: null, compare: false });
    if ($('annot')) { $('annot').hidden = true; $('stage').classList.remove('comparing'); $('cmpPane').hidden = true; $('cmpAfterLabel').hidden = true;
      $('inspectBar').hidden = true; $('edInstruction').value = ''; $('edMsg').textContent = ''; }
    showFiles();
  }

  function wire() {
    window.addEventListener('message', onMessage);
    $('previewFrame').addEventListener('load', () => { st.ready = false; st.inspecting = false; hello(); setTimeout(hello, 600); render(); });
    $('attachBtn').addEventListener('click', () => {
      $('attachInput').accept = filesOn() ? `${PICTURES},application/pdf,video/mp4,video/quicktime,.pdf,.mp4,.mov` : PICTURES;
      $('attachInput').click();
    });
    $('attachInput').addEventListener('change', e => { addFiles([...e.target.files]); e.target.value = ''; });
    // Paste or drop a screenshot straight into the conversation.
    $('chatInput').addEventListener('paste', e => {
      const files = [...(e.clipboardData && e.clipboardData.files || [])].filter(f => f.type.startsWith('image/'));
      if (files.length) { e.preventDefault(); addFiles(files); }
    });
    $('chatCol').addEventListener('dragover', e => { if ([...e.dataTransfer.types].includes('Files')) e.preventDefault(); });
    $('chatCol').addEventListener('drop', e => { const f = [...e.dataTransfer.files]; if (f.length) { e.preventDefault(); addFiles(f); } });
    for (const b of [$('edPickBtn'), $('inspectToggle')]) b.addEventListener('click', () => setInspect(!st.inspecting));
    document.addEventListener('keydown', e => { if (e.key === 'Escape' && st.inspecting) setInspect(false); });
    $('edShotBtn').addEventListener('click', () => $('edShotInput').click());
    $('edShotInput').addEventListener('change', e => { if (e.target.files[0]) setShot(e.target.files[0]); e.target.value = ''; });
    document.querySelectorAll('#annot [data-tool]').forEach(b => b.addEventListener('click', () => {
      st.tool = b.dataset.tool; document.querySelectorAll('#annot [data-tool]').forEach(x => x.setAttribute('aria-pressed', x === b ? 'true' : 'false'));
    }));
    $('annotClear').addEventListener('click', () => { if (st.shot) { st.shot.regions = []; st.shot.paths = []; drawShot(); } });
    $('annotRemove').addEventListener('click', () => { if (st.shot) URL.revokeObjectURL(st.shot.url); st.shot = null; $('annot').hidden = true; render(); });
    wireCanvas();
    $('edSend').addEventListener('click', send);
    // Editor show/hide (desktop) and a button for it next to "Preview".
    const toggle = h('button', { class: 'ghost', id: 'editorToggle', type: 'button', 'aria-controls': 'editor', 'data-i18n': 'showEditor' }, t('showEditor'));
    $('togglePreviewBtn').after(toggle);
    toggle.addEventListener('click', () => {
      if (mobile()) { setPane('edit'); return; }
      ws().classList.toggle('editor-hidden');
      try { localStorage.setItem('148ai_editor', ws().classList.contains('editor-hidden') ? 'hidden' : 'shown'); } catch { /* */ }
      render();
    });
    $('editorClose').addEventListener('click', () => { ws().classList.add('editor-hidden'); try { localStorage.setItem('148ai_editor', 'hidden'); } catch { /* */ } render(); });
    try {
      if (localStorage.getItem('148ai_editor') === 'hidden') ws().classList.add('editor-hidden');
      const w = Number(localStorage.getItem('148ai_edit_w')); if (w) setEditWidth(w);
      // The project rail stays open on a computer, as in the owner's example (2026-11-23); it closes only when the person
      // closes it (148ai_sb, app.js). The old 1600px rule served three side-by-side areas, which the shell no longer has.
    } catch { /* defaults */ }
    syncSidebar();
    $('sbOpen').addEventListener('click', () => { try { localStorage.setItem('148ai_sb_open', '1'); } catch { /* */ } });
    $('previewEditBtn').addEventListener('click', () => setPane('edit'));
    // Project navigation is shared between desktop and mobile.
    const tabs = [...document.querySelectorAll('#mobileTabs button[data-pane]')];
    tabs.forEach(b => b.addEventListener('click', () => setPane(b.dataset.pane)));
    $('mobileTabs').addEventListener('keydown', event => {
      const index = tabs.indexOf(event.target);
      if (index < 0 || !['ArrowLeft','ArrowRight','Home','End'].includes(event.key)) return;
      event.preventDefault();
      const rtl = document.documentElement.dir === 'rtl';
      const step = (event.key === 'ArrowLeft') === rtl ? 1 : -1;
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : (index + step + tabs.length) % tabs.length;
      tabs[next].click();
      tabs[next].focus();
    });
    $('togglePreviewBtn').addEventListener('click', () => setPane(st.pane === 'preview' ? 'chat' : 'preview'));
    $('closePreviewBtn').addEventListener('click', () => setPane('chat'));
    $('editorClose').addEventListener('click', () => setPane('preview'));
    setPane('chat');
    // The editor separator: drag (pointer) or arrow keys.
    const sp = $('editSplitter'); const rtl = () => document.documentElement.dir === 'rtl';
    sp.addEventListener('pointerdown', e => {
      sp.setPointerCapture(e.pointerId); sp.classList.add('drag');
      const frames = [$('previewFrame'), $('compareFrame')]; frames.forEach(f => { f.style.pointerEvents = 'none'; });
      const move = ev => { const r = ws().getBoundingClientRect(); setEditWidth(rtl() ? ev.clientX - r.left : r.right - ev.clientX); };
      const up = () => { sp.classList.remove('drag'); frames.forEach(f => { f.style.pointerEvents = ''; }); sp.removeEventListener('pointermove', move); sp.removeEventListener('pointerup', up); };
      sp.addEventListener('pointermove', move); sp.addEventListener('pointerup', up);
    });
    sp.addEventListener('keydown', e => {
      const cur = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--edit-w')) || 300;
      const grow = (e.key === 'ArrowLeft') !== rtl() ? 1 : -1;
      if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') { e.preventDefault(); setEditWidth(cur + 16 * grow); }
    });
    render();
  }
  document.addEventListener('DOMContentLoaded', wire);
  return { onPreview, onChangeAccepted, reset, render, pendingCount: () => st.pending.length, uploadPending, clearPending,
           _state: st, _locate: onSelection, setPane };
})();
window.VE = VE;
