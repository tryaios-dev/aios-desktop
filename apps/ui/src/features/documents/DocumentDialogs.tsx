import { ConfirmDialog } from '@/components/ui/overlays'
import { LEVEL_META } from '@/components/ui/chips'
import { answerRestricted, useSaveQuestion } from './saving'

/** Save a copy from a Sensitive project (C19, design 29), or of material at CONFIDENTIAL or above
 * (Security levels F12): asked every time. The stored project value stays restricted (D7). */
export function DocumentDialogs() {
  const question = useSaveQuestion((s) => s.question)
  const level = question?.level ? LEVEL_META[question.level].label : null
  const why = question?.sensitive
    ? `${question.project} is a Sensitive project.${level ? ` What it holds is ${level}.` : ''}`
    : `What it holds is ${level ?? 'from your documents'}.`
  return (
    <ConfirmDialog
      open={!!question}
      onOpenChange={(o) => {
        if (!o) answerRestricted(false)
      }}
      title="Save a copy outside AIOS?"
      description={`${why} Once saved, the copy is a normal file: AIOS no longer encrypts it or knows where it goes. Keep it somewhere that suits ${question?.sensitive && !level ? 'its Sensitive label' : `the level ${level ?? 'it has'}`}.`}
      confirmLabel="Save a copy"
      onConfirm={() => answerRestricted(true)}
    />
  )
}
