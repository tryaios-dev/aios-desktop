import { describe, expect, it } from 'vitest'
import { AnswerKnowledge } from '@aios/bridge-contract'
import { coverageLine, notFoundLine, sendAlongOf, shownSources, suggestionsOf } from './KnowledgeAnswer'

describe('Send this answer too (Security levels F10, R11)', () => {
  const stays = { kind: 'stays', line: 'This answer is SECRET, so it stays on this computer.' }
  it('is offered only when the backend says the level allows the model', () => {
    expect(sendAlongOf({ kind: 'answer', used: true, level: 'restricted', may_add: true }, false)).toEqual({ kind: 'choice', added: false })
    expect(sendAlongOf({ kind: 'answer', used: true, level: 'secret', may_add: false }, false)).toEqual(stays)
  })

  it('is not offered when the backend says nothing about it (fails closed)', () => {
    expect(sendAlongOf({ kind: 'answer', used: true, level: 'secret' }, false)).toEqual(stays)
  })

  it('says the answer stays when a source was raised after it was sent (T8, R10)', () => {
    expect(sendAlongOf({ kind: 'answer', used: true, level: 'secret', may_add: false, added: true }, true)).toEqual(stays)
  })

  it('gives the real reason when the level alone would let it go', () => {
    expect(sendAlongOf({ kind: 'answer', used: true, level: 'restricted', may_add: false }, false)).toEqual({ kind: 'stays', line: 'This answer stays on this computer: the project is Sensitive, or your organisation keeps documents here.' })
  })

  it('keeps the choice for an answer with no level (files of the conversation)', () => {
    expect(sendAlongOf({ kind: 'chosen', used: true }, true)).toEqual({ kind: 'choice', added: true })
  })
})

describe('answers from My secure knowledge', () => {
  it('say how much of the library was searched (whole-library F8)', () => {
    expect(coverageLine({ kind: 'answer', searched: 412, total: 430, waiting: 18, failed: 0 })).toBe(
      'Searched 412 of 430 documents. 18 are still being read.',
    )
    expect(coverageLine({ kind: 'find', searched: 3, total: 4, waiting: 0, failed: 1 })).toBe(
      'Searched 3 of 4 documents. 1 could not be read.',
    )
    expect(coverageLine({ kind: 'answer', searched: 1, total: 1, waiting: 1 })).toBe('Searched 1 of 1 document. 1 is still being read.')
  })

  it('say nothing about coverage for documents the person chose', () => {
    expect(coverageLine({ kind: 'chosen' })).toBeNull()
  })

  it('offer the documents that seem to hold the answer to a normal question (found in QA)', () => {
    const k = AnswerKnowledge.parse({ kind: 'none', used: false, suggest: [{ doc_id: 'd1', name: 'Employee handbook.docx' }] })
    expect(suggestionsOf(k)).toEqual([{ doc_id: 'd1', name: 'Employee handbook.docx' }])
    expect(coverageLine(k)).toBeNull() // nothing was searched for the answer itself
    expect(suggestionsOf({ kind: 'answer', used: true, suggest: [{ doc_id: 'd1', name: 'x' }] })).toEqual([])
    expect(suggestionsOf({ kind: 'none' })).toEqual([])
  })

  it('show no sources for an answer that says the documents do not hold it (found in QA)', () => {
    const passage = { n: 1, doc_id: 'd1', name: 'Travel policy.html', page: 1, place: 'page 1', text: 'Hotels: 140 euros.' }
    const notFound = AnswerKnowledge.parse({ kind: 'answer', used: true, not_found: true, searched: 16, total: 16 })
    expect(shownSources(notFound, [passage])).toEqual([])
    expect(notFoundLine(notFound, [passage])).toBe('Not in your documents: AIOS read 1 passage from 1 document, and none of it answers this.')
    const found = AnswerKnowledge.parse({ kind: 'answer', used: true })
    expect(shownSources(found, [passage])).toEqual([passage])
    expect(notFoundLine(found, [passage])).toBeNull()
    expect(shownSources({ kind: 'find' }, [passage])).toEqual([]) // a list shows its files itself
  })
})

describe('Use my knowledge (found in testing)', () => {
  it('clears the chosen files when Auto or Off is chosen, and unticking keeps the setting', async () => {
    const { useKnowledgeUse } = await import('./knowledgeUse')
    const s = useKnowledgeUse.getState()
    s.toggle('c9', 'd1')
    expect(useKnowledgeUse.getState().mode.c9).toBe('chosen')
    useKnowledgeUse.getState().setMode('c9', 'auto')
    expect(useKnowledgeUse.getState().chosen.c9).toEqual([])
    useKnowledgeUse.getState().setChosen('c9', ['d1'])
    useKnowledgeUse.getState().setMode('c9', 'chosen')
    useKnowledgeUse.getState().toggle('c9', 'd1') // untick the last file
    expect(useKnowledgeUse.getState().mode.c9).toBe('chosen')
    useKnowledgeUse.getState().setMode('c9', 'off')
    expect(useKnowledgeUse.getState().chosen.c9).toEqual([])
  })
})
