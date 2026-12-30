import { ConfirmDialog } from '@/components/ui/overlays'
import { LEVEL_META } from '@/components/ui/chips'
import { answerRestricted, useSaveQuestion, type Question } from './saving'

/** The words of the question before a copy leaves AIOS (C19, Security levels F12). */
export function saveQuestionWords(q: Omit<Question, 'resolve'>): { title: string; description: string; confirmLabel: string } {
  const level = q.level ? LEVEL_META[q.level].label : null
  const why = q.sensitive
    ? `${q.project} is a Sensitive project.${level ? ` What it holds is ${level}.` : ''}`
    : level
      ? `What it holds is ${level}.`
      : 'It holds material from your documents.'
  const suits = level ? `the level ${level}` : q.sensitive ? 'its Sensitive label' : 'what it holds'
  const saveAs = q.action === 'save_as'
  return {
    title: saveAs ? 'Save this answer outside AIOS?' : 'Save a copy outside AIOS?',
    description: `${why} Once saved, the ${saveAs ? 'file' : 'copy'} is a normal file: AIOS no longer encrypts it or knows where it goes. Keep it somewhere that suits ${suits}.`,
    confirmLabel: saveAs ? 'Save as a file' : 'Save a copy',
  }
}

/** Save as or Save a copy from a Sensitive project (C19, design 29), or of material at
 * CONFIDENTIAL or above (Security levels F12): asked every time. The stored project value stays
 * restricted (D7). */
export function DocumentDialogs() {
  const question = useSaveQuestion((s) => s.question)
  const words = question ? saveQuestionWords(question) : { title: '', description: '', confirmLabel: '' }
  return (
    <ConfirmDialog
      open={!!question}
      onOpenChange={(o) => {
        if (!o) answerRestricted(false)
      }}
      title={words.title}
      description={words.description}
      confirmLabel={words.confirmLabel}
      onConfirm={() => answerRestricted(true)}
    />
  )
}
