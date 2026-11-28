import { describe, expect, it } from 'vitest'
import type { OutlineNodePublic } from '../api/client'
import {
  addChildNode,
  addSiblingAfter,
  insertSiblingsAfter,
  replaceNodeSubtree,
} from './outlineTreeOps'

function node(
  id: string,
  level: number,
  parent: string | null,
  sort: number,
  children: OutlineNodePublic[] = [],
): OutlineNodePublic {
  return { id, title: `T-${id}`, level, parent_id: parent, target_words: 1000, sort, children }
}

function tree(): OutlineNodePublic[] {
  return [
    node('a', 1, null, 0, [node('a1', 2, 'a', 0), node('a2', 2, 'a', 1)]),
    node('b', 1, null, 1),
  ]
}

describe('outlineTreeOps', () => {
  it('addChildNode appends a child at parent level + 1 (nested target)', () => {
    const out = addChildNode(tree(), 'a1')
    const a1 = out[0].children![0]
    expect(a1.children).toHaveLength(1)
    expect(a1.children![0]).toMatchObject({ title: '新节点', level: 3, parent_id: 'a1', sort: 0 })
    expect(out[0].children).toHaveLength(2)
    expect(out[1].children).toHaveLength(0)
  })

  it('addChildNode caps level at 6', () => {
    const deep = [node('x', 6, null, 0)]
    expect(addChildNode(deep, 'x')[0].children![0].level).toBe(6)
  })

  it('addSiblingAfter inserts after target with same level/parent and renumbers sort', () => {
    const out = addSiblingAfter(tree(), 'a1')
    const kids = out[0].children!
    expect(kids.map((k) => k.id)).toEqual(['a1', kids[1].id, 'a2'])
    expect(kids[1]).toMatchObject({ title: '新节点', level: 2, parent_id: 'a' })
    expect(kids.map((k) => k.sort)).toEqual([0, 1, 2])
  })

  it('insertSiblingsAfter forces parent/level of target onto inserted nodes', () => {
    const extra = [node('n1', 5, 'zzz', 9), node('n2', 5, 'zzz', 9)]
    const out = insertSiblingsAfter(tree(), 'a', extra)
    expect(out.map((n) => n.id)).toEqual(['a', 'n1', 'n2', 'b'])
    expect(out[1]).toMatchObject({ level: 1, parent_id: null })
    expect(out.map((n) => n.sort)).toEqual([0, 1, 2, 3])
  })

  it('replaceNodeSubtree keeps id, updates title and rebinds children parent/sort', () => {
    const next = node('ignored', 2, null, 0, [node('c1', 3, 'x', 7), node('c2', 3, 'x', 8)])
    next.title = '新标题'
    const out = replaceNodeSubtree(tree(), 'a1', next)
    const a1 = out[0].children![0]
    expect(a1.id).toBe('a1')
    expect(a1.title).toBe('新标题')
    expect(a1.children!.map((c) => [c.id, c.parent_id, c.sort])).toEqual([
      ['c1', 'a1', 0],
      ['c2', 'a1', 1],
    ])
    expect(out[0].children![1].title).toBe('T-a2')
  })

  it('replaceNodeSubtree with unknown id leaves the tree equal', () => {
    expect(replaceNodeSubtree(tree(), 'nope', node('q', 1, null, 0))).toEqual(tree())
  })
})
