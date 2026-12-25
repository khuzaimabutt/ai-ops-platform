// Written by `python -m aiops build-inbox-demo` from aiops/billread.py.
const PATTERNS = {
 "one": {
  "MONEY": [
   "(?<a>US\\$|A\\$|C\\$|\\$|£|€|₹|\\b(?:USD|GBP|EUR|PKR|INR|AUD|CAD|AED|SAR)\\b|\\bRs\\.?(?=\\s?\\d))\\s?(?<n>\\d{1,3}(?:[,.' ]\\d{3})+(?:[.,]\\d{1,2})?(?!\\d)|\\d+(?:[.,]\\d{1,2})?(?![\\d,.]*\\d))|(?<m>\\d{1,3}(?:[,.' ]\\d{3})+(?:[.,]\\d{1,2})?(?!\\d)|\\d+(?:[.,]\\d{1,2})?(?![\\d,.]*\\d))\\s?(?<b>€|£|USD|GBP|EUR|PKR|INR|AUD|CAD|AED|SAR)(?![A-Za-z])",
   "i"
  ],
  "BILL": [
   "\\b(invoice|bill|amount due|balance due|payment due|total due|statement of account|INV[-/# ]?\\d+)\\b",
   "i"
  ],
  "PAID": [
   "\\b(payment (?:was |has been )?(?:received|successful|confirmed)|we(?:'|’)?(?: ha)?ve received your payment|thank(?:s| you) for your payment|receipt (?:for|from)|your receipt|payment receipt|paid in full|has been paid|amount paid)\\b",
   "i"
  ],
  "NOT_BILL": [
   "\\b(quote|quotation|estimate|proposal|pro[- ]?forma|purchase order|credit note|remittance advice)\\b",
   "i"
  ],
  "CHANGED": [
   "(?:\\b(?:new|changed|updated?|different|revised|switched|moved|changing)\\b[^.!?]{0,60}\\b(?:bank(?:ing)?|account|iban|payment|remittance) (?:details?|information|account|number|instructions)\\b|\\b(?:bank(?:ing)?|account|payment|remittance) (?:details?|information|account|number|instructions)\\b[^.!?]{0,50}\\b(?:have|has|had|are|is|been)?\\s*(?:recently )?(?:changed|updated|new|moved|different)\\b|\\bnew bank\\b|\\bchanged banks?\\b)",
   "i"
  ],
  "SUB": [
   "\\bsub-?\\s?total\\b|\\btax\\b|\\bvat\\b|\\bgst\\b|\\bdiscount\\b|\\bsave\\b|\\bcredit\\b|\\bprevious\\b|\\blast (?:month|bill|payment)\\b|\\blate fee\\b",
   "i"
  ],
  "DUE": [
   "\\b(?:due(?: date)?|payable|pay(?:ment)?(?: is)?(?: due)?|to be paid|settle(?:d)?)\\s*(?:by|on|before|date|is|:|-|no later than|\\s)*\\s*(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day,? )?(?:the )?(?<date>\\d{4}-\\d{2}-\\d{2}|\\d{1,2}[/.]\\d{1,2}[/.]\\d{2,4}|\\d{1,2}-\\d{1,2}-\\d{4}|\\d{1,2}[/-](?:september|february|november|december|january|october|august|march|april|june|july|sept|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[/-]\\d{2,4}|(?:september|february|november|december|january|october|august|march|april|june|july|sept|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\\.? \\d{1,2}(?:st|nd|rd|th)?(?:,? \\d{4})?|\\d{1,2}(?:st|nd|rd|th)?(?: of)? (?:september|february|november|december|january|october|august|march|april|june|july|sept|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\\.?(?:,? \\d{4})?)",
   "i"
  ],
  "BY": [
   "\\b(?:by|before|no later than|on or before)\\s+(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day,? )?(?:the )?(?<date>\\d{4}-\\d{2}-\\d{2}|\\d{1,2}[/.]\\d{1,2}[/.]\\d{2,4}|\\d{1,2}-\\d{1,2}-\\d{4}|\\d{1,2}[/-](?:september|february|november|december|january|october|august|march|april|june|july|sept|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[/-]\\d{2,4}|(?:september|february|november|december|january|october|august|march|april|june|july|sept|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\\.? \\d{1,2}(?:st|nd|rd|th)?(?:,? \\d{4})?|\\d{1,2}(?:st|nd|rd|th)?(?: of)? (?:september|february|november|december|january|october|august|march|april|june|july|sept|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\\.?(?:,? \\d{4})?)",
   "i"
  ],
  "NET": [
   "\\bnet[ -]?(?<a>\\d{1,3})\\b|\\b(?<d>\\d{1,3}) days net\\b|\\b(?:within|in) (?<b>\\d{1,3}) days\\b|\\b(?<c>\\d{1,3}) days? (?:from|after|of) (?:the )?(?:invoice|receipt|date)",
   "i"
  ],
  "NOW": [
   "\\bdue (?:up)?on receipt\\b|\\bpayable (?:up)?on receipt\\b|\\bdue (?:immediately|today)\\b",
   "i"
  ],
  "ISSUED": [
   "\\b(?:invoice date|date of issue|issued?(?: on| date)?|bill date|dated?)\\s*[:\\s]\\s*(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day,? )?(?<date>\\d{4}-\\d{2}-\\d{2}|\\d{1,2}[/.]\\d{1,2}[/.]\\d{2,4}|\\d{1,2}-\\d{1,2}-\\d{4}|\\d{1,2}[/-](?:september|february|november|december|january|october|august|march|april|june|july|sept|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[/-]\\d{2,4}|(?:september|february|november|december|january|october|august|march|april|june|july|sept|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\\.? \\d{1,2}(?:st|nd|rd|th)?(?:,? \\d{4})?|\\d{1,2}(?:st|nd|rd|th)?(?: of)? (?:september|february|november|december|january|october|august|march|april|june|july|sept|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\\.?(?:,? \\d{4})?)",
   "i"
  ],
  "IBAN": [
   "\\b[A-Z]{2}\\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?\\b",
   ""
  ],
  "ENDING": [
   "\\b(?:account|a/c|iban)\\b[^.\\n]{0,40}?\\bending(?: in| with)?:? ?[*x•.]*(\\d{4})\\b",
   "i"
  ],
  "ACCOUNT": [
   "\\b(?:account|a/c|acct|acc)\\.?\\s*(?:number|no\\b\\.?|num\\b\\.?|#)?\\s*(?:is\\b|now\\b|:|-|#|\\s)*\\s*(?<n>[*xX•]{2,}[ -]?\\d{4}|\\d(?:[ -]?\\d){5,17})(?!\\d)",
   "i"
  ],
  "BANK": [
   "\\b(?:bank(?:ing)?|iban|sort(?: code)?|routing|swift|bic|bsb|ifsc|beneficiary|wire|ach|transfer|remit(?:tance)?|account name|account holder|pay (?:in)?to)\\b",
   "i"
  ],
  "THEIRS": [
   "\\b(?:your|customer|client|member|utility)\\s+(?:account|a/c)",
   "i"
  ],
  "PAY_TO": [
   "\\b(?:transfer|pay|paid|wire|send|remit|deposit)\\b(?:(?!\\b(?:text|sms|call|whatsapp|fax|phone|mobile|photo|copy)\\b)(?:[^.\\n]|\\.\\d)){0,40}?\\b(?:to|into)\\b:?\\s*(?<n>\\d(?:[ -]?\\d){7,19})(?!\\d)|\\b\\d{2}[- ]\\d{2}[- ]\\d{2}\\b[^\\w\\n]{1,6}(?<m>\\d{8})\\b",
   "i"
  ]
 },
 "totals": [
  [
   "\\b(?:total|amount|balance|payment) (?:now )?(?:due|payable|owing|outstanding)\\b|\\bplease pay\\b|\\bamount to pay\\b|\\bdue now\\b",
   "i"
  ],
  [
   "\\bthis (?:invoice|bill|payment|instal?lment)\\b(?=\\s*:?\\s*(?:US\\$|A\\$|C\\$|\\$|£|€|₹|\\b(?:USD|GBP|EUR|PKR|INR|AUD|CAD|AED|SAR)\\b|\\bRs\\.?(?=\\s?\\d))\\s?\\d)",
   "i"
  ],
  [
   "\\bgrand total\\b|\\binvoice total\\b|\\btotal amount\\b|\\binvoice amount\\b|(?<=[\\d )])=(?= ?\\S)",
   "i"
  ],
  [
   "\\btotal\\b(?! (?:hours|tax|vat|discount|project|contract|budget|price of))",
   "i"
  ],
  [
   "\\bamount\\b|\\binvoice\\b|\\bbill\\b|\\bfor\\b",
   "i"
  ]
 ],
 "numbers": [
  [
   "\\b(?:invoice|bill|inv)\\s*(?:no\\b\\.?|number|num\\b\\.?|id|ref(?:erence)?|#|№)\\s*(?:is\\b)?\\s*[:#]?\\s*(?<id>(?=[A-Z0-9/._-]*\\d)[A-Z0-9][A-Z0-9/._-]{1,24})",
   "i"
  ],
  [
   "\\b(?:invoice|bill)\\s*[:#(]?\\s*(?<id>(?=[A-Z0-9/._-]*\\d)[A-Z0-9][A-Z0-9/._-]{1,24})",
   "i"
  ],
  [
   "\\b(?:reference|ref|document)\\s*(?:no\\b\\.?|number|#)?\\s*[:#]\\s*(?<id>(?=[A-Z0-9/._-]*\\d)[A-Z0-9][A-Z0-9/._-]{1,24})",
   "i"
  ],
  [
   "(?<id>\\bINV[-/ ]?\\d[A-Z0-9/-]{0,20})",
   "i"
  ]
 ],
 "months": [
  [
   "january",
   1
  ],
  [
   "jan",
   1
  ],
  [
   "february",
   2
  ],
  [
   "feb",
   2
  ],
  [
   "march",
   3
  ],
  [
   "mar",
   3
  ],
  [
   "april",
   4
  ],
  [
   "apr",
   4
  ],
  [
   "may",
   5
  ],
  [
   "june",
   6
  ],
  [
   "jun",
   6
  ],
  [
   "july",
   7
  ],
  [
   "jul",
   7
  ],
  [
   "august",
   8
  ],
  [
   "aug",
   8
  ],
  [
   "september",
   9
  ],
  [
   "sept",
   9
  ],
  [
   "sep",
   9
  ],
  [
   "october",
   10
  ],
  [
   "oct",
   10
  ],
  [
   "november",
   11
  ],
  [
   "nov",
   11
  ],
  [
   "december",
   12
  ],
  [
   "dec",
   12
  ]
 ],
 "signs": {
  "us$": "$",
  "usd": "$",
  "$": "$",
  "£": "£",
  "gbp": "£",
  "€": "€",
  "eur": "€",
  "rs": "Rs ",
  "rs.": "Rs ",
  "pkr": "Rs ",
  "inr": "₹",
  "₹": "₹",
  "a$": "A$",
  "aud": "A$",
  "c$": "C$",
  "cad": "C$",
  "aed": "AED ",
  "sar": "SAR "
 },
 "unnamed": "Not named in the email",
 "price_jump": 0.15
};
