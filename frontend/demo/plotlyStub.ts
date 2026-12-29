/** plotly 는 4.6MB 라 데모에 싣지 않는다. 쓰는 화면(지식 그래프)은 「못 받았다」 로 보인다. */
const missing = () => {
  throw new Error('데모판에는 이 그림을 싣지 않았습니다.')
}
export default { react: missing, purge: () => undefined }
