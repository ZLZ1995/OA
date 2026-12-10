export function returnedReviewRound(status?: string) {
  switch (status) {
    case 'FIRST_REVIEW_REJECTED': return 'FIRST'
    case 'SECOND_REVIEW_REJECTED': return 'SECOND'
    case 'THIRD_REVIEW_REJECTED': return 'THIRD'
    default: return undefined
  }
}
