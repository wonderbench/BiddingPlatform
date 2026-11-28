import { describe, expect, it } from 'vitest'
import { ApiError } from '../../api/client'
import { buildAckPayload, resolveRequiredAcknowledgements } from './parseConfirmAck'

describe('resolveRequiredAcknowledgements', () => {
  it.each([
    [
      'data list wins',
      new ApiError('x', 40000, 409, { required_acknowledgements: ['empty_scores', 'low_confidence'] }),
      ['empty_scores', 'low_confidence'],
    ],
    ['code 40041', new ApiError('x', 40041, 409), ['empty_scores']],
    ['code 40043', new ApiError('x', 40043, 409), ['low_confidence']],
    ['code 40047 (both gates)', new ApiError('x', 40047, 409), ['empty_scores', 'low_confidence']],
    ['unrelated ApiError', new ApiError('x', 50000, 500), []],
    ['non-ApiError', new Error('boom'), []],
  ])('%s', (_name, err, expected) => {
    expect(resolveRequiredAcknowledgements(err)).toEqual(expected)
  })
})

describe('buildAckPayload', () => {
  it('both gates reported -> both acknowledgements in one payload (deadlock regression)', () => {
    expect(buildAckPayload(['empty_scores', 'low_confidence'])).toEqual({
      acknowledge_empty_scores: true,
      acknowledge_low_confidence: true,
    })
  })

  it('single gate only acknowledges that gate', () => {
    expect(buildAckPayload(['empty_scores'])).toEqual({
      acknowledge_empty_scores: true,
      acknowledge_low_confidence: false,
    })
    expect(buildAckPayload(['low_confidence'])).toEqual({
      acknowledge_empty_scores: false,
      acknowledge_low_confidence: true,
    })
  })
})
