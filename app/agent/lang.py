"""Language detection without a model.

Script ranges decide Tamil and Hindi (Devanagari) instantly. For Latin text we
count marker words. Short, neutral replies ("ok", "yes", "5") and plain addresses
return None, so the conversation keeps its current language.
"""
import re

LANGS = ("en", "hinglish", "hi", "ta")

# Words that exist in both languages are in neither list: do, to, me, the, are, main, so, hi.
HINGLISH = set("""hai hain hu hoon hun ho hoga hogi tha thi raha rahi rahe rahunga rahungi nahi nahin nhi nai mat kal aaj parso haan haa han ji mera meri mere mujhe mujhko humne hum maine aap aapka aapke apna
karo kar karna kariye kijiye karke karta karunga kiya kiye kya kab kaun kyun kyu kaha kahan kitna kitne kaise bhai bhaiya yaar ghar pe par ke ka ki ko se tak wala wali aur ya lekin agar toh bhi phir dobara abhi ab
chahiye theek thik sahi galat accha acha bhej bhejo bhejna bhejiye dena dijiye dedo lena lunga aana aao aaja jao jana aaya gaya gayi mila diya batao bata paise paisa khulla subah shaam sham dopahar raat baje baad pehle
din hafte jaldi kuch koi sab matlab mangaya mangwaya wapas naya dusra band pata padosi ye yeh woh wo zarurat somvar mangalvar budhvar guruvar shukravar shanivar ravivar itwar""".split())
TANGLISH = set("""naalai nalai nalaiku naalaiku naalaikku illa illai ille venda vendam vendaam sari seri enna irukku iruku irukken veedu veetla vanakkam romba nandri panni pannunga pannu pannala kaalai kaalaila
maalai saayangaalam saayangalam madhiyam inniku innaikku kaasu panam aama aamaa theriyum theriyala anuppunga anupunga vaanga varala podunga edhukku ennoda enaku enakku naan nenga neenga ungal pakkathula arugil mela
manikku thaan venum""".split())
ENGLISH = set("""want don't dont didn't not can could will won't would should home house come my your you we they he she is was were have has had at in on it after before near send day paid who what when why where how
this that there here now later right again already received get got give back new wrong correct for with and but if be am i'm i'll i because only just any some someone nobody never available interested leave keep wait check""".split())
# English words that Hinglish speakers use too. They only count when there is no Hinglish word around
LOANWORDS = set("""please deliver delivery delivered tomorrow today morning evening afternoon noon night
monday tuesday wednesday thursday friday saturday sunday address order ordered time call called cash pay online cancel return office parcel money change message number busy""".split())

WORD = re.compile(r"[a-zA-Z']+")


def detect(text: str) -> str | None:
    tamil = sum(1 for ch in text if "\u0b80" <= ch <= "\u0bff")
    deva = sum(1 for ch in text if "\u0900" <= ch <= "\u097f")
    if tamil >= 2 and tamil >= deva:
        return "ta"
    if deva >= 2:
        return "hi"
    words = [w.lower() for w in WORD.findall(text)]
    if not words:
        return None
    hl = sum(w in HINGLISH for w in words)
    tl = sum(w in TANGLISH for w in words)
    en = sum(w in ENGLISH for w in words) + (0 if hl else sum(w in LOANWORDS for w in words))
    if tl >= 1 and tl >= hl:
        return "ta"  # Tanglish speakers get Tamil-script replies (bonus requirement)
    if hl >= 2 or (hl >= 1 and hl >= en):
        return "hinglish"
    if en >= 2 or (en >= 1 and len(words) >= 3):
        return "en"
    return None
